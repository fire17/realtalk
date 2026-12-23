"""Talking over it when the speakers are loud: does the real transcriber tell his words from ours? The room is pretended, nothing is played."""
import asyncio, os, sys, tempfile
from pathlib import Path

os.environ["REALTALK_HOME"] = tempfile.mkdtemp(prefix="realtalk-test-")
sys.path.insert(0, str(Path(__file__).parent.parent)); sys.path.insert(0, str(Path(__file__).parent))
import pytest
from realtalk import hearing
from realtalk.engine import Engine
from room import FAR, NEAR
from test_offline import through


async def main():
    good = bad = 0
    for volume in (.6, .75, .9, 1.0):
        sent, mp = [], pytest.MonkeyPatch()
        scenes = [(0, None), (0, 2.6), (1, 2.6), (2, 2.6), (1, None), (2, None)]
        opened = through(mp, volume, scenes, by_words=True, sent=sent); mp.undo()
        e = Engine(silent=True, mic=False); e.hold = True; texts = []

        async def heard(item, text): texts.append(text)
        e._heard = heard
        e.spawn(e.run()); await e._ready()
        for n, (k, at) in enumerate(scenes):
            chunks = [c for i, got, _ in sent if i == n for c in got]
            texts.clear()
            for c in chunks: await e._append(c)
            if chunks:
                for _ in range(25): await e._append(b"\0" * 1920)
                await asyncio.sleep(3.5)
            verdicts = [(t, hearing.not_speech(t, e.settings.transcribe_prompt) or hearing.over_us(t, FAR[k % 3][0], True)) for t in texts]
            stops = any(not why for _, why in verdicts)
            ok = stops == bool(at)
            good, bad = good + ok, bad + (not ok)
            print(f"{'PASS' if ok else 'FAIL'} {volume:.0%} {'he says: ' + NEAR[k % 3][0] if at else 'only it speaks'} | sound sent {len(chunks) * .04:.1f}s, sure {any(s for i, _, s in sent if i == n)} |", "; ".join(f"{t!r}{' (' + why + ')' if why else ''}" for t, why in verdicts), flush=True)
        await e.close()
    print(f"{good}/{good + bad} passed", flush=True); os._exit(0)

asyncio.run(main())
