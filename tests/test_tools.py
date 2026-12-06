#!/usr/bin/env python3
"""End-to-end automated verification suite for Motion Director Kirin Edition.

Validates:
1. Skill structure, YAML frontmatter (`name: motion-director-kirin`), and relative markdown links.
2. Kirin hardware prober (`hw_encode.py --gpu-info --json`).
3. Kirin Vulkan Maleoon GPU + MediaCodec VPU selftest (`vulkan_canvas.py --selftest --mode vulkan`).
4. Synthetic 120 BPM audio + 30 fps beat-flashing video fixture generation.
5. All core Python+FFmpeg inspection & mastering tools:
   beat_grid, sheet, hit_strip, loudness, master (--no-device-export), align_check (PASS + drifted FAIL), eleven (--dry-run).
"""

from __future__ import annotations

import array
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path


SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"


def run(cmd: list[str], expect_codes: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if proc.returncode not in expect_codes:
        raise AssertionError(
            f"Command failed (rc={proc.returncode}, expected {expect_codes}): {' '.join(cmd)}\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc


def check_skill_structure() -> None:
    print("[1/10] Validating SKILL.md frontmatter and relative links...")
    skill_md = SKILL_DIR / "SKILL.md"
    assert skill_md.exists(), f"Missing {skill_md}"
    text = skill_md.read_text(encoding="utf-8")
    assert text.startswith("---\n"), "SKILL.md must start with YAML frontmatter"
    fm_end = text.index("\n---\n", 4)
    frontmatter = text[4:fm_end]
    assert "name: motion-director-kirin" in frontmatter, "Missing skill name 'motion-director-kirin' in frontmatter"
    assert "description:" in frontmatter, "Missing description in frontmatter"

    links = re.findall(r"\[[^\]]+\]\((\./[^)]+)\)", text)
    assert len(links) >= 10, f"Expected >= 10 relative reference links in SKILL.md, found {len(links)}"
    for rel in links:
        target = (SKILL_DIR / rel).resolve()
        assert target.exists(), f"Broken link in SKILL.md: {rel} -> {target}"

    for jpath in [
        SKILL_DIR / "resources" / "templates" / "shot-list.schema.json",
        SKILL_DIR / "examples" / "sample-shot-list.json",
    ]:
        json.loads(jpath.read_text(encoding="utf-8"))
    print(f"  PASS ({len(links)} links verified, JSON valid)")


def test_hw_encode_gpu_info() -> dict:
    print("[2/10] Testing hw_encode.py (--gpu-info --json)...")
    proc = run([sys.executable, str(SCRIPTS_DIR / "hw_encode.py"), "--gpu-info", "--json"])
    data = json.loads(proc.stdout)
    assert "encoder" in data and "video_args" in data and "vulkan_gpu" in data
    vk = data["vulkan_gpu"]
    print(
        f"  PASS (encoder={data['encoder']}, hw={data['is_hardware']}, "
        f"vulkan={vk.get('available')}:{vk.get('device_name')})"
    )
    return data


def test_vulkan_canvas_selftest(work: Path) -> Path:
    print("[3/10] Testing vulkan_canvas.py (--selftest --mode vulkan)...")
    out_mp4 = work / "kirin_vulkan_selftest.mp4"
    proc = run([
        sys.executable, str(SCRIPTS_DIR / "vulkan_canvas.py"),
        "--selftest", "--mode", "vulkan", "--width", "1280", "--height", "720",
        "--fps", "30", "--duration", "1.5", "--out", str(out_mp4),
    ])
    # Extract JSON payload (GPU driver logs may precede JSON on stdout/stderr)
    raw = proc.stdout
    json_start = raw.find("{")
    assert json_start != -1, f"No JSON found in vulkan_canvas output:\n{raw}"
    data = json.loads(raw[json_start:])
    shot = data["vulkan_shot"]
    assert out_mp4.exists() and out_mp4.stat().st_size > 10000
    print(
        f"  PASS (gpu={shot['gpu_device']}, encoder={shot['encoder']}, "
        f"render_fps={shot['render_fps']}, size={shot['output_kb']} KB)"
    )
    return out_mp4


def generate_fixtures(work: Path) -> tuple[Path, Path, Path]:
    print("[4/10] Generating synthetic 120 BPM audio + 30 fps video fixtures...")
    sr = 48000
    dur = 6.0
    total = int(sr * dur)
    buf = array.array("h", [0] * total)

    beat_freqs = [110.0, 146.8, 164.8, 196.0, 130.8, 174.6, 220.0, 246.9, 123.5, 185.0, 207.7, 261.6]
    for b_idx in range(12):
        start = int(round(b_idx * 0.5 * sr))
        is_downbeat = (b_idx % 4) == 0
        kick_amp = 14000.0 if is_downbeat else 9000.0
        tone_f = beat_freqs[b_idx]
        hit_len = int(0.45 * sr)
        for i in range(hit_len):
            pos = start + i
            if pos >= total:
                break
            t = i / float(sr)
            env_kick = math.exp(-38.0 * t)
            kick = kick_amp * env_kick * math.sin(2.0 * math.pi * (140.0 * math.exp(-18.0 * t) + 45.0) * t)
            env_note = math.exp(-5.0 * t)
            note = 3200.0 * env_note * math.sin(2.0 * math.pi * tone_f * t)
            buf[pos] = int(max(-32767, min(32767, buf[pos] + kick + note)))

    song_wav = work / "song_120bpm.wav"
    with wave.open(str(song_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        if sys.byteorder != "little":
            buf.byteswap()
        wf.writeframes(buf.tobytes())

    aligned_mp4 = work / "draft_aligned.mp4"
    run([
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", "color=c=0x10141A:s=640x360:r=30:d=6",
        "-i", str(song_wav),
        "-vf",
        "drawbox=x=20:y=20:w=600:h=320:color=0xFF4D2E@1.0:t=fill:"
        "enable='between(t,0.0,0.08)+between(t,1.99,2.08)+between(t,3.99,4.08)'",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30", "-fps_mode", "cfr",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-shortest", str(aligned_mp4),
    ])

    drifted_mp4 = work / "draft_drifted_150ms.mp4"
    run([
        "ffmpeg", "-y", "-v", "error",
        "-i", str(aligned_mp4),
        "-af", "adelay=150|150",
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        str(drifted_mp4),
    ])

    print("  PASS (fixtures ready)")
    return song_wav, aligned_mp4, drifted_mp4


def test_beat_grid(song_wav: Path, work: Path) -> Path:
    print("[5/10] Testing beat_grid.py (120 BPM + click track)...")
    grid_json = work / "beat_grid.json"
    click_wav = work / "click_check.wav"
    proc = run([
        sys.executable, str(SCRIPTS_DIR / "beat_grid.py"),
        str(song_wav), "--out", str(grid_json), "--click-out", str(click_wav), "--json",
    ])
    data = json.loads(proc.stdout)
    bpm = data["bpm"]
    assert 117.5 <= bpm <= 122.5, f"Expected ~120 BPM, got {bpm}"
    assert data["beat_count"] >= 10
    assert grid_json.exists() and click_wav.exists() and click_wav.stat().st_size > 1000
    print(f"  PASS (detected BPM={bpm}, beats={data['beat_count']}, bars={data['bar_count']})")
    return grid_json


def test_sheet(video_mp4: Path, work: Path) -> Path:
    print("[6/10] Testing sheet.py (0.25s contact sheet)...")
    out_png = work / "sheet.png"
    meta_json = work / "sheet_meta.json"
    proc = run([
        sys.executable, str(SCRIPTS_DIR / "sheet.py"),
        str(video_mp4), "--interval", "0.25", "--cols", "6", "--width", "240",
        "--out", str(out_png), "--meta-out", str(meta_json), "--json",
    ])
    data = json.loads(proc.stdout)
    assert out_png.exists() and out_png.stat().st_size > 1000
    assert data["tile_count"] >= 20
    print(f"  PASS ({data['tile_count']} tiles, labeled={data['labeled']}, size={out_png.stat().st_size} bytes)")
    return out_png


def test_hit_strip(video_mp4: Path, grid_json: Path, work: Path) -> Path:
    print("[7/10] Testing hit_strip.py (frame strip around 2.0s hit)...")
    hits_dir = work / "hits"
    proc = run([
        sys.executable, str(SCRIPTS_DIR / "hit_strip.py"),
        str(video_mp4), "--hits", "2.0", "--beat-grid", str(grid_json), "--bars", "2",
        "--radius", "3", "--width", "200", "--out-dir", str(hits_dir), "--json",
    ])
    data = json.loads(proc.stdout)
    assert data["strip_count"] >= 1
    first_strip = Path(data["strips"][0]["output"])
    assert first_strip.exists() and first_strip.stat().st_size > 1000
    print(f"  PASS ({data['strip_count']} strip(s), sample={first_strip.name})")
    return first_strip


def test_loudness_and_master(video_mp4: Path, work: Path) -> Path:
    print("[8/10] Testing loudness.py & master.py (-14 LUFS, -c:v copy, --no-device-export)...")
    proc_before = run([sys.executable, str(SCRIPTS_DIR / "loudness.py"), str(video_mp4), "--json"])
    before_data = json.loads(proc_before.stdout)
    assert before_data["primary"]["integrated_lufs"] is not None

    mastered_mp4 = work / "final_mastered.mp4"
    proc_master = run([
        sys.executable, str(SCRIPTS_DIR / "master.py"),
        str(video_mp4), "--out", str(mastered_mp4), "--no-device-export", "--json",
    ])
    m_data = json.loads(proc_master.stdout)
    assert mastered_mp4.exists() and m_data["video_stream_copied"] is True

    proc_after = run([sys.executable, str(SCRIPTS_DIR / "loudness.py"), str(mastered_mp4), "--check", "--json"])
    after_data = json.loads(proc_after.stdout)
    assert after_data["status"] == "PASS", f"Mastered loudness failed check: {after_data}"
    print(
        f"  PASS (before={m_data['before']['integrated_lufs']} LUFS -> "
        f"after={m_data['after']['integrated_lufs']} LUFS, TP={m_data['after']['true_peak_dbtp']} dBTP)"
    )
    return mastered_mp4


def test_align_check(song_wav: Path, aligned_mp4: Path, drifted_mp4: Path) -> None:
    print("[9/10] Testing align_check.py (aligned PASS + 150ms drifted FAIL)...")
    proc_ok = run([
        sys.executable, str(SCRIPTS_DIR / "align_check.py"),
        str(song_wav), str(aligned_mp4), "--check", "--json",
    ])
    ok_data = json.loads(proc_ok.stdout)
    assert ok_data["status"] in ("PASS", "WARN") and abs(ok_data["drift_ms"]) <= 30.0

    proc_bad = run(
        [
            sys.executable, str(SCRIPTS_DIR / "align_check.py"),
            str(song_wav), str(drifted_mp4), "--check", "--json",
        ],
        expect_codes=(2,),
    )
    bad_data = json.loads(proc_bad.stdout)
    assert bad_data["status"] == "FAIL"
    assert 125.0 <= bad_data["drift_ms"] <= 195.0
    print(f"  PASS (aligned drift={ok_data['drift_ms']:+.2f}ms [{ok_data['status']}], drifted={bad_data['drift_ms']:+.2f}ms [FAIL])")


def test_eleven_dry_run(work: Path) -> None:
    print("[10/10] Testing eleven.py (--dry-run for voice, sfx, music)...")
    for args in [
        ["voice", "--text", "Every frame is code.", "--out", str(work / "v.mp3"), "--dry-run"],
        ["sfx", "--prompt", "crisp paper snap", "--duration", "0.8", "--out", str(work / "s.mp3"), "--dry-run"],
        ["music", "--prompt", "minimalist 120 bpm synth pulse", "--duration", "15", "--out", str(work / "m.mp3"), "--dry-run"],
    ]:
        proc = run([sys.executable, str(SCRIPTS_DIR / "eleven.py")] + args)
        data = json.loads(proc.stdout)
        assert data.get("dry_run") is True and "endpoint" in data and "payload" in data
    print("  PASS (all 3 subcommands validated)")


def main() -> int:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        print("Error: ffmpeg and ffprobe must be installed to run end-to-end tests.", file=sys.stderr)
        return 1

    save_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    check_skill_structure()
    test_hw_encode_gpu_info()

    if save_dir:
        save_dir.mkdir(parents=True, exist_ok=True)
        work = save_dir
        cleanup = None
    else:
        cleanup = tempfile.TemporaryDirectory(prefix="motion_director_kirin_test_")
        work = Path(cleanup.name)

    try:
        test_vulkan_canvas_selftest(work)
        song_wav, aligned_mp4, drifted_mp4 = generate_fixtures(work)
        grid_json = test_beat_grid(song_wav, work)
        test_sheet(aligned_mp4, work)
        test_hit_strip(aligned_mp4, grid_json, work)
        test_loudness_and_master(aligned_mp4, work)
        test_align_check(song_wav, aligned_mp4, drifted_mp4)
        test_eleven_dry_run(work)
        print("\nALL 10 KIRIN VERIFICATION SUITES PASSED!")
        return 0
    finally:
        if cleanup is not None:
            cleanup.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
