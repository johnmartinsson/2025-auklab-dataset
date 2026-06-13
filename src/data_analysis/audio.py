import importlib

import numpy as np


def count_samples_outside_unit_range(audio_window):
    return np.sum(np.abs(audio_window) >= 1, axis=0)


def max_consecutive_true(mask):
    if not np.any(mask):
        return 0

    padded = np.concatenate(([False], mask, [False]))
    changes = np.flatnonzero(padded[1:] != padded[:-1])
    starts = changes[0::2]
    ends = changes[1::2]
    return int(np.max(ends - starts))


def compute_soundscape_indices(audio_window, sample_rate, channel=1, nperseg=2048):
    features = importlib.import_module('maad.features')
    sound = importlib.import_module('maad.sound')

    channel_index = channel - 1
    if audio_window.ndim == 1:
        wave = audio_window
    else:
        wave = audio_window[:, channel_index]

    wave = np.asarray(wave, dtype=np.float32)
    Sxx_power, _, fn, _ = sound.spectrogram(
        x=wave,
        fs=sample_rate,
        window='hann',
        nperseg=nperseg,
        noverlap=nperseg // 2,
        verbose=False,
        display=False,
        savefig=None,
    )

    NDSI, rBA, antroPh, bioPh = features.soundscape_index(
        Sxx_power,
        fn,
        flim_bioPh=(500, 6000),
        flim_antroPh=(0, 500),
        R_compatible='soundecology',
    )

    return {
        'NDSI': float(NDSI),
        'rBA': float(rBA),
        'antroPh': float(antroPh),
        'bioPh': float(bioPh),
    }


class AudioQualityStats:
    def __init__(self, near_silence_threshold=1e-4, flatness_threshold=1e-7, dc_offset_threshold=0.01):
        self.near_silence_threshold = near_silence_threshold
        self.flatness_threshold = flatness_threshold
        self.dc_offset_threshold = dc_offset_threshold
        self.channel_count = 0
        self.window_count = 0
        self.sample_count = 0
        self.float_headroom_counts = None
        self.sample_sums = None
        self.current_silent_runs = None
        self.max_silent_runs = None
        self.current_flat_runs = None
        self.max_flat_runs = None
        self.previous_sample = None

    def update(self, audio_window):
        audio_window = np.asarray(audio_window)
        if audio_window.ndim == 1:
            audio_window = audio_window[:, None]

        if self.channel_count == 0:
            self._initialize(audio_window.shape[1])

        self.window_count += 1
        self.sample_count += len(audio_window)
        self.sample_sums += np.sum(audio_window, axis=0, dtype=np.float64)
        self.float_headroom_counts += count_samples_outside_unit_range(audio_window)
        self._update_silent_runs(audio_window)
        self._update_flat_runs(audio_window)
        self.previous_sample = audio_window[-1].copy()

    def _initialize(self, channel_count):
        self.channel_count = channel_count
        self.float_headroom_counts = np.zeros(channel_count, dtype=np.int64)
        self.sample_sums = np.zeros(channel_count, dtype=np.float64)
        self.current_silent_runs = np.zeros(channel_count, dtype=np.int64)
        self.max_silent_runs = np.zeros(channel_count, dtype=np.int64)
        self.current_flat_runs = np.ones(channel_count, dtype=np.int64)
        self.max_flat_runs = np.ones(channel_count, dtype=np.int64)

    def _update_silent_runs(self, audio_window):
        silent = np.abs(audio_window) <= self.near_silence_threshold
        for channel in range(self.channel_count):
            runs = self._true_run_lengths(silent[:, channel])
            if runs.size == 0:
                self.current_silent_runs[channel] = 0
                continue

            if silent[0, channel]:
                runs[0] += self.current_silent_runs[channel]

            self.max_silent_runs[channel] = max(self.max_silent_runs[channel], np.max(runs))
            self.current_silent_runs[channel] = runs[-1] if silent[-1, channel] else 0

    def _update_flat_runs(self, audio_window):
        identical = np.zeros(audio_window.shape, dtype=bool)
        if self.previous_sample is not None:
            identical[0] = np.abs(audio_window[0] - self.previous_sample) <= self.flatness_threshold
        if len(audio_window) > 1:
            identical[1:] = np.abs(np.diff(audio_window, axis=0)) <= self.flatness_threshold

        for channel in range(self.channel_count):
            runs = self._true_run_lengths(identical[:, channel])
            if runs.size == 0:
                self.current_flat_runs[channel] = 1
                continue

            starts_with_true = identical[0, channel]
            if starts_with_true:
                sample_runs = runs.copy()
                sample_runs[0] += self.current_flat_runs[channel]
            else:
                sample_runs = runs + 1

            self.max_flat_runs[channel] = max(self.max_flat_runs[channel], np.max(sample_runs))
            if identical[-1, channel]:
                self.current_flat_runs[channel] = sample_runs[-1]
            else:
                self.current_flat_runs[channel] = 1

    def _true_run_lengths(self, values):
        if not np.any(values):
            return np.array([], dtype=np.int64)

        padded = np.concatenate(([False], values, [False]))
        changes = np.flatnonzero(padded[1:] != padded[:-1])
        starts = changes[0::2]
        ends = changes[1::2]
        return (ends - starts).astype(np.int64)

    def summary(self):
        if self.sample_count == 0:
            dc_offsets = np.array([], dtype=np.float64)
        else:
            dc_offsets = self.sample_sums / self.sample_count

        max_abs_dc_offset = float(np.max(np.abs(dc_offsets))) if dc_offsets.size else 0.0
        return {
            'window_count': self.window_count,
            'sample_count': self.sample_count,
            'channel_count': self.channel_count,
            'max_consecutive_near_silent_samples': int(np.max(self.max_silent_runs)) if self.channel_count else 0,
            'max_consecutive_near_identical_samples': int(np.max(self.max_flat_runs)) if self.channel_count else 0,
            'max_abs_dc_offset': max_abs_dc_offset,
            'has_meaningful_dc_offset': max_abs_dc_offset >= self.dc_offset_threshold,
            'float_headroom_sample_count': int(np.sum(self.float_headroom_counts)) if self.channel_count else 0,
            'near_silent_by_channel': self.max_silent_runs.tolist() if self.channel_count else [],
            'near_identical_by_channel': self.max_flat_runs.tolist() if self.channel_count else [],
            'dc_offset_by_channel': dc_offsets.tolist(),
            'float_headroom_by_channel': self.float_headroom_counts.tolist() if self.channel_count else [],
        }