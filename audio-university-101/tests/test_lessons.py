"""Run the Audio Programming 101 helper scripts on repo and synthetic audio."""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

REPO = Path(__file__).resolve().parents[2]
LESSONS = REPO / "audio-university-101"
AUDIO = REPO / "brutal-truth-audio-processing" / "part-5-python-spectrogram" / "audio"
PCM_WAV = AUDIO / "speech-16k.wav"
MULAW_WAV = AUDIO / "speech-g711-mulaw-8k.wav"
G711_UP_WAV = AUDIO / "speech-g711-upsampled-16k.wav"
INSPECT = LESSONS / "lesson_01_inspect_wav.py"
G711 = LESSONS / "lesson_03_g711.py"
FRAMES = LESSONS / "lesson_b1_frames.py"
SCORE = LESSONS / "capstone_score.py"
LABELS = LESSONS / "labels.csv"
PRACTICE_WAV = LESSONS / "audio" / "library-after-vase.wav"
RMS_TWO_FRAMES = REPO / "rms_two_frames.py"
LIST_QUIET = REPO / "list_quiet_stretches.py"
SPLIT_SEGMENTS = LESSONS / "lesson_b1_split_segments.py"
MISSING_CLIP = "Get the practice clip"


def _run(script: Path, args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("BEHAVIORALSIGNALS_API_KEY", None)
    env.pop("BEHAVIORALSIGNALS_CID", None)
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=cwd or REPO,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def _write_pcm(path: Path, *, rate: int, frames: bytes) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(frames)


def _assert_usage(proc: subprocess.CompletedProcess[str], usage: str) -> None:
    assert proc.returncode == 2
    assert proc.stdout == ""
    assert usage in proc.stderr
    assert "IndexError" not in proc.stderr
    assert "FileNotFoundError" not in proc.stderr
    assert "Traceback" not in proc.stderr


def test_lesson_01_inspects_repo_pcm_and_mulaw():
    pcm = _run(INSPECT, [str(PCM_WAV)])
    assert pcm.returncode == 0, pcm.stderr
    assert "chunk id: RIFF | format: WAVE" in pcm.stdout
    assert "audio format: 1 = PCM (linear)" in pcm.stdout
    assert "sample rate: 16000 Hz" in pcm.stdout
    assert "duration: 3.520 s" in pcm.stdout
    assert "first 8 samples:" in pcm.stdout

    mulaw = _run(INSPECT, [str(MULAW_WAV)])
    assert mulaw.returncode == 0, mulaw.stderr
    assert "audio format: 7 = G.711 mu-law" in mulaw.stdout
    assert "sample rate: 8000 Hz" in mulaw.stdout
    assert "wave module:" in mulaw.stdout


def test_lesson_01_synthetic_wav(tmp_path: Path):
    samples = struct.pack("<8h", 0, 100, -100, 200, -200, 300, -300, 0)
    wav = tmp_path / "speech-16k.wav"
    _write_pcm(wav, rate=16000, frames=samples * 20)
    proc = _run(INSPECT, [str(wav)])
    assert proc.returncode == 0, proc.stderr
    assert "sample rate: 16000 Hz" in proc.stdout
    assert "frames: 160" in proc.stdout


def test_lesson_01_no_args_prints_usage():
    _assert_usage(
        _run(INSPECT, []),
        "Usage: python audio-university-101/lesson_01_inspect_wav.py <wav_path>",
    )


def test_lesson_03_repo_wideband_and_upsampled_g711():
    proc = _run(G711, [str(PCM_WAV), str(G711_UP_WAV)])
    assert proc.returncode == 0, proc.stderr
    assert str(PCM_WAV) in proc.stdout
    assert str(G711_UP_WAV) in proc.stdout
    assert proc.stdout.count("sample rate: 16000") == 2
    assert "share above 4 kHz:" in proc.stdout
    assert "share below 300 Hz:" in proc.stdout
    assert "99% rolloff (Hz):" in proc.stdout

    blocks = [block for block in proc.stdout.strip().split("\n") if block]
    # Two files, five printed lines each.
    assert len(blocks) == 10
    wideband_share = float(blocks[2].split(":")[1])
    g711_share = float(blocks[7].split(":")[1])
    wideband_roll = float(blocks[4].split(":")[1])
    g711_roll = float(blocks[9].split(":")[1])
    assert wideband_share > g711_share
    assert g711_share < 0.001
    assert wideband_roll > g711_roll
    assert wideband_roll > 4000
    assert g711_roll < 4000


def test_lesson_03_synthetic_tones(tmp_path: Path):
    rate = 16000
    t = np.arange(rate, dtype=np.float64) / rate
    low = tmp_path / "tone-1k.wav"
    high = tmp_path / "tone-6k.wav"
    sf.write(low, 0.2 * np.sin(2 * np.pi * 1000 * t), rate)
    sf.write(high, 0.2 * np.sin(2 * np.pi * 6000 * t), rate)

    low_proc = _run(G711, [str(low)])
    high_proc = _run(G711, [str(high)])
    assert low_proc.returncode == 0, low_proc.stderr
    assert high_proc.returncode == 0, high_proc.stderr
    low_share = float(
        [line for line in low_proc.stdout.splitlines() if "share above 4 kHz" in line][0].split(":")[1]
    )
    high_share = float(
        [line for line in high_proc.stdout.splitlines() if "share above 4 kHz" in line][0].split(":")[1]
    )
    assert low_share < 0.01
    assert high_share > 0.9
    assert "sample rate: 16000" in low_proc.stdout
    assert "99% rolloff (Hz):" in high_proc.stdout


def test_lesson_03_no_args_prints_usage():
    _assert_usage(
        _run(G711, []),
        "Usage: python audio-university-101/lesson_03_g711.py <wav_path> [<wav_path> ...]",
    )


def test_lesson_b1_frames_repo_and_synthetic_audio(tmp_path: Path):
    for path, rate in ((PCM_WAV, 16000), (MULAW_WAV, 8000)):
        proc = _run(FRAMES, [str(path)])
        assert proc.returncode == 0, proc.stderr
        assert f"sample rate: {rate} Hz" in proc.stdout
        assert "20 ms:" in proc.stdout
        assert "100 ms:" in proc.stdout
        assert "chunks of 100 ms:" in proc.stdout
        assert "quiet stretches (s):" in proc.stdout

    # 1 second of 16 kHz silence: every 100 ms chunk is quiet.
    silent = tmp_path / "silence-16k.wav"
    _write_pcm(silent, rate=16000, frames=b"\x00\x00" * 16000)
    proc = _run(FRAMES, [str(silent)])
    assert proc.returncode == 0, proc.stderr
    assert "sample rate: 16000 Hz" in proc.stdout
    assert "quiet chunks (below -40 dBFS): 10" in proc.stdout


def test_lesson_b1_no_args_prints_usage():
    _assert_usage(
        _run(FRAMES, []),
        "Usage: python audio-university-101/lesson_b1_frames.py <wav_path>",
    )


def test_capstone_score_runs_on_labels_csv():
    proc = _run(SCORE, [str(LABELS)])
    assert proc.returncode == 0, proc.stderr
    assert "scored: 9 | failed (counted separately): 1" in proc.stdout
    assert "accuracy:" in proc.stdout
    assert "UAR:" in proc.stdout
    assert "macro-F1:" in proc.stdout
    assert "recall angry" in proc.stdout
    assert "condition phone" in proc.stdout
    assert "condition wideband" in proc.stdout


def test_capstone_no_args_prints_usage():
    _assert_usage(
        _run(SCORE, []),
        "Usage: python audio-university-101/capstone_score.py <labels_csv>",
    )


def _assert_missing_practice_clip(proc: subprocess.CompletedProcess[str]) -> None:
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert "Could not find the practice clip:" in proc.stderr
    assert MISSING_CLIP in proc.stderr
    assert "Traceback" not in proc.stderr
    assert "FileNotFoundError" not in proc.stderr


def test_au102_scripts_missing_clip_points_to_readme(tmp_path: Path):
    missing = str(tmp_path / "library-after-vase.wav")
    _assert_missing_practice_clip(_run(RMS_TWO_FRAMES, [missing]))
    _assert_missing_practice_clip(_run(LIST_QUIET, [missing]))
    _assert_missing_practice_clip(_run(SPLIT_SEGMENTS, [missing]))


@pytest.mark.skipif(
    not PRACTICE_WAV.is_file(),
    reason="practice clip is not in the repository",
)
def test_au102_labs_on_practice_clip():
    rms = _run(RMS_TWO_FRAMES, [str(PRACTICE_WAV)])
    assert rms.returncode == 0, rms.stderr
    assert "42.82 s: 320 samples, plain average -221, RMS 5384, -15.7 dBFS" in rms.stdout
    assert "8.12 s: 320 samples, plain average -1, RMS 21, -64.1 dBFS" in rms.stdout

    quiet = _run(LIST_QUIET, [str(PRACTICE_WAV)])
    assert quiet.returncode == 0, quiet.stderr
    assert "quiet stretches in 0.00-49.00 s: 86 (whole file: 86)" in quiet.stdout

    split = _run(SPLIT_SEGMENTS, [str(PRACTICE_WAV)])
    assert split.returncode == 0, split.stderr
    assert "speech segments: 18" in split.stdout
