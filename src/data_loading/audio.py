import importlib
import json
import os
import subprocess
import time

import numpy as np

from src.data_loading.common import DataLoader


class AudioLoader(DataLoader):
	def load_file(self, row, backend='auto'):
		backend = self.resolve_backend(row, backend)
		started_at = time.perf_counter()

		if backend == 'ffmpeg':
			audio, sample_rate = self.load_file_with_ffmpeg(row['file_path'])
		elif backend == 'soundfile':
			audio, sample_rate = self.load_file_with_soundfile(row['file_path'])
		else:
			raise ValueError(f"Unknown audio backend: {backend}")

		return audio, sample_rate, backend, time.perf_counter() - started_at

	def resolve_backend(self, row, backend):
		if backend != 'auto':
			return backend

		extension = os.path.splitext(row['file_path'])[1].lower()
		return 'ffmpeg' if extension == '.opus' else 'soundfile'

	def load_file_with_soundfile(self, file_path):
		sf = importlib.import_module('soundfile')
		audio, sample_rate = sf.read(file_path, dtype='float32', always_2d=True)
		return audio, sample_rate

	def load_file_with_ffmpeg(self, file_path):
		sample_rate, channel_count = self.get_ffmpeg_audio_info(file_path)
		command = [
			'ffmpeg',
			'-nostdin',
			'-v', 'error',
			'-i', file_path,
			'-f', 'f32le',
			'-acodec', 'pcm_f32le',
			'-',
		]

		try:
			result = subprocess.run(command, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
		except subprocess.CalledProcessError as exc:
			error = exc.stderr.decode(errors='replace').strip()
			raise RuntimeError(f"ffmpeg decode failed: {error}") from exc

		audio = np.frombuffer(result.stdout, dtype=np.float32)
		if audio.size % channel_count != 0:
			raise RuntimeError('ffmpeg decoded an incomplete audio frame')

		return audio.reshape(-1, channel_count), sample_rate

	def get_ffmpeg_audio_info(self, file_path):
		command = [
			'ffprobe',
			'-v', 'error',
			'-select_streams', 'a:0',
			'-show_entries', 'stream=sample_rate,channels',
			'-of', 'json',
			file_path,
		]
		result = subprocess.run(command, check=True, text=True, capture_output=True)
		streams = json.loads(result.stdout).get('streams', [])
		if not streams:
			raise RuntimeError(f"No audio stream found: {file_path}")

		stream = streams[0]
		return int(stream['sample_rate']), int(stream['channels'])

	def iter_loaded_windows(self, audio, sample_rate, window_seconds=5.0, include_partial=False, show_progress=False):
		frames_per_window = int(sample_rate * window_seconds)
		window_count = len(audio) // frames_per_window
		if include_partial and len(audio) % frames_per_window:
			window_count += 1

		stop = len(audio) if include_partial else window_count * frames_per_window
		starts = range(0, stop, frames_per_window)
		for start in self.progress(starts, show_progress, desc='Audio windows', total=window_count):
			window = audio[start:start + frames_per_window]
			if not include_partial and len(window) < frames_per_window:
				continue

			yield window

	def iter_file_windows(self, row, window_seconds=5.0, include_partial=False, show_progress=False, backend='soundfile'):
		if backend != 'soundfile':
			audio, sample_rate, _, _ = self.load_file(row, backend=backend)
			yield from self.iter_loaded_windows(audio, sample_rate, window_seconds, include_partial, show_progress)
			return

		sf = importlib.import_module('soundfile')

		with sf.SoundFile(row['file_path']) as audio_file:
			frames_per_window = int(audio_file.samplerate * window_seconds)
			window_count = len(audio_file) // frames_per_window
			blocks = audio_file.blocks(
				blocksize=frames_per_window,
				dtype='float32',
				always_2d=True,
			)

			for window in self.progress(blocks, show_progress, desc='Audio windows', total=window_count):
				if not include_partial and len(window) < frames_per_window:
					continue

				yield window

	def iter_windows(self, window_seconds=5.0, include_partial=False, show_progress=False, backend='soundfile'):
		for row in self.progress(self.rows, show_progress, desc='Audio files'):
			for window in self.iter_file_windows(row, window_seconds, include_partial, show_progress, backend):
				yield row, window
