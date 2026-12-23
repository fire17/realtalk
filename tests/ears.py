"""How often does it take its own voice for a person, how often does it notice a person, and can the longer look (voice.Talker.person) tell
them apart? In pretended rooms that get worse and worse. Silent. A pretended room is not a real one: for that, `realtalk sound replay`.

.venv/bin/python tests/ears.py"""
import sys, os, tempfile, time
os.environ["REALTALK_HOME"]=tempfile.mkdtemp(prefix="realtalk-test-")
from pathlib import Path
R_=Path(__file__).parent.parent; sys.path[:0]=[str(R_),str(R_/"tests")]
import numpy as np
from concurrent.futures import ProcessPoolExecutor
import room as rm
from realtalk import audio
R=24000
import hashlib, pathlib
SAID, KEPT = rm.speech.__wrapped__, pathlib.Path(tempfile.gettempdir()) / "realtalk-voices"
KEPT.mkdir(exist_ok=True)


def speech(text, voice):          # said once, then from a file: with several at a time some came out empty
    f = KEPT / (hashlib.sha1((text + voice).encode()).hexdigest() + ".npy")
    if not f.exists():
        tmp = f.with_name(f"{f.stem}.{os.getpid()}.npy")
        np.save(tmp, SAID(text, voice))
        tmp.replace(f)
    return np.load(f)


rm.speech = speech


class Rough(rm.Live):
    """The same speakers, driven harder: `rough` times as much of what no canceller can undo."""
    def __init__(self, volume, rough=1., seed=1, delay_ms=70): super().__init__(volume, seed, delay_ms); self.rough=rough
    def step(self, far):
        n,x=len(far),far/32767; g=self.g
        o=np.tanh(x*g*2.2)/2.2+0.12*np.tanh(x*g*2.2)**3
        o=o+self.rough*(self.rng.normal(size=n)*np.convolve(np.abs(o),np.ones(240)/240,"same")*.18+.25*np.abs(o)*np.sign(np.roll(o,7))*(g>.15))
        self.out=np.concatenate((self.out[n:],o)); seg=self.out[:len(self.out)-self.delay][-(4800+n):]
        return np.fft.irfft(np.fft.rfft(seg,16384)*self.F,16384)[4800:4800+n]*30000+self.rng.normal(size=n)*25
def run(a):
    volume,rough,near=a; now=[100.]
    audio.time=type("T",(),{"monotonic":staticmethod(lambda:now[0]),"time":time.time})
    c,room=audio.EchoCanceller(),Rough(volume,rough); sp=audio.Speaker(canceller=None); sp._open=lambda:None
    g=audio.VoiceGate(300,lambda:c.talker.talking); late=np.random.default_rng(4); out=[]
    for n,(k,at) in enumerate([(0,None),(1,None),(2,None),(0,None),(1,None),(0,2.6),(1,2.6),(2,2.6),(0,3.4),(1,3.4),(2,3.0)]):
        sp.write(f"r{n}",(rm.speech(*rm.FAR[k%3])*.8*32767).astype("<i2").tobytes()); sp.end(f"r{n}")
        person=np.zeros(R*14); length=0
        if at: v=rm.speech(*rm.NEAR[k%3])*near; length=len(v)/R; person[int(at*R):int(at*R)+len(v)]=v
        first,i,look,since=None,0,{},0
        while sp.queue or i<6*R:
            far=b""
            for _ in range(2): b=bytearray(audio.MS*20); sp._fill(b,len(b)); far+=bytes(b)
            c.played(far,now[0]); mic=room.step(np.frombuffer(far,"<i2").astype(float))+person[i:i+960]; now[0]+=.04
            pcm=c.clean(np.clip(mic,-32768,32767).astype("<i2").tobytes(),now[0]+late.uniform(0,.012))
            if not g.open and c.talker.maybe: sp.listen_closely()
            if g.pass_(pcm,True,now[0]) and first is None: first,since=i/R,c.talker.steps
            if first is not None:
                for d in (.4,.8,1.2):
                    if d not in look and i/R>=first+d: look[d]=c.talker.person(since)
            i+=960
        g.pass_(b"",False,now[0]); out.append((at,first,look))
    return a,out
if __name__=="__main__":
    places=[(v,r,near) for r in (1,2.5,4) for v in (.44,.6,.75) for near in (5000,2500)]
    with ProcessPoolExecutor(4) as p: rows=[x for _,o in p.map(run,places) for x in o]
    own=[l for at,f,l in rows if not at and f is not None]; his=[l for at,f,l in rows if at and f is not None and -.1<=f-at<1.8]
    early=[l for at,f,l in rows if at and f is not None and not -.1<=f-at<1.8]
    print("only itself:",sum(not at for at,_,_ in rows),"opened",len(own),"| person:",sum(bool(at) for at,_,_ in rows),"opened",len(his),"at the wrong time",len(early))
    from realtalk.voice import Talker
    for d in (.4,.8,1.2):
        a=[l[d] for l in own+early if d in l]; b=[l[d] for l in his if d in l]
        print(f"after {d}s, with the limit at {Talker.SOMEBODY}: its own voice known in {sum(x<Talker.SOMEBODY for x in a)} of {len(a)}, a person lost in {sum(x<Talker.SOMEBODY for x in b)} of {len(b)}")
