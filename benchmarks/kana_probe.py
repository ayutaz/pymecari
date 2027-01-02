import sys,os,time,platform,json,statistics,psutil
from pathlib import Path
from jsut_label import _parse_basic5000
os.sched_setaffinity(0,{min(os.sched_getaffinity(0))})
corpus=_parse_basic5000(Path('text_kana/basic5000.yaml'))
texts=[x.get('text_level2') or x.get('text_level1') for x in corpus.values()][:1000]
k=sys.argv[1]
t=time.perf_counter()
if k in ('pymecari','previous'):
    from pymecari import Analyzer
    import pymecari
    assert (k=="previous")==Path(pymecari.__file__).resolve().is_relative_to(Path("previous").resolve())
    engine=Analyzer("prons",offline=True)
    read=engine.pronunciation
    batch=lambda ts:engine.pronunciation_batch(ts,num_threads=1)
elif k=='chibi':
    import chibi_yomi,torch
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    engine=chibi_yomi.load("model",device="cpu")
    engine.set_dictionary(chibi_yomi.WORDS)
    read=lambda s:engine.read_tokens([s])[0]
    batch=engine.read_tokens
elif k=='yomogi':
    from yomogi import Yomogi
    read=Yomogi().read
elif k=='haqumei':
    from haqumei import Haqumei
    read=Haqumei().g2k
else:
    import pyopenjtalk
    assert (k=='pyopenjtalk')==Path(pyopenjtalk.__file__).resolve().is_relative_to(Path('original').resolve())
    read=lambda s:pyopenjtalk.g2p(s,kana=True)
read(texts[0])
first=(time.perf_counter()-t)*1000
for x in texts[:20]: read(x)
rss=psutil.Process().memory_info().rss/1048576
speeds=[];batches=[]
for _ in range(3):
    t=time.perf_counter()
    for x in texts:read(x)
    speeds.append(len(texts)/(time.perf_counter()-t))
    if 'batch' in globals():
        t=time.perf_counter()
        for a in range(0,len(texts),64):
            block=texts[a:a+64]
            assert len(batch(block))==len(block)
        batches.append(len(texts)/(time.perf_counter()-t))
data=dict(name=k,first_ms=first,warm_mib=rss,serial=speeds,batch=batches,host=platform.platform(),python=platform.python_version())
print("KANA",json.dumps(data))
Path("reports/kana-"+k+".json").write_text(json.dumps(data))
