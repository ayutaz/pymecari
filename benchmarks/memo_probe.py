"""Run from a checkout with two matched native builds and psutil."""
import os,sys,json,hashlib,time,statistics as st,subprocess,platform
from pathlib import Path
import psutil
from bench_windows_dispatch import CORPUS
import jsut_label

def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def worker():
    from pymecari import Analyzer
    p=psutil.Process()
    if hasattr(p,"cpu_affinity"):
        p.cpu_affinity([p.cpu_affinity()[0]])
    texts=json.loads(Path("cache-input.json").read_text(encoding="utf-8"))
    def results(a,x):
        return list(a.analyze_iter(x,num_threads=1,batch_size=64,output="result"))
    for cmd in sys.stdin:
        mode=cmd.strip()
        start=time.perf_counter()
        with Analyzer("prons_pitch",offline=True) as a:
            a.analyze(texts[0])
            opened=time.perf_counter()-start
            data=CORPUS if mode=="repeat" else texts[128:]
            results(a,data[:128] if mode=="repeat" else texts[:128])
            rss=p.memory_info().rss
            start=time.perf_counter()
            rows=results(a,data)
            elapsed=time.perf_counter()-start
            assert len(rows)==len(data)
            full=digest([x.to_dict() for x in rows])
            del rows
        with Analyzer("prons",offline=True) as a:
            for t in texts[:128]:a.pronunciation(t)
            start=time.perf_counter()
            y=[a.pronunciation(t) for t in data]
            serial=time.perf_counter()-start
        print(json.dumps([opened*1000,rss/1048576,len(data)/elapsed,len(data)/serial,full,digest(y)]),flush=True)

def main():
    from pymecari import download_model
    for m in ["prons","prons_pitch"]:download_model(m)
    rows,meta=jsut_label.load(local_dir=Path(os.environ["LABELS"]) if "LABELS" in os.environ else None)
    assert meta["sha256"]["basic5000.yaml"]=="9879f4157f057630e095d6397a10ecbd7b459231b5eb009b7f64a4e7c8caef70"
    texts=list(dict.fromkeys(r["text"] for r in rows))[:1128]
    assert len(texts)==1128
    Path("cache-input.json").write_text(json.dumps(texts),encoding="utf-8")
    print("HOST",platform.system(),platform.release(),platform.machine(),platform.python_version(),platform.processor(),digest(texts),flush=True)
    processes={}
    try:
        for name in sys.argv[1:]:
            lib=Path(name)
            if lib.is_dir():lib=next(f for f in lib.iterdir() if f.suffix in {".so",".dll",".dylib"})
            env=dict(os.environ,PYMECARI_NATIVE_LIB=str(lib.resolve()),PYMECARI_OFFLINE="1")
            if name.startswith("prev/"):env["PYTHONPATH"]="prev"
            processes[name]=subprocess.Popen([sys.executable,__file__,"--worker"],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        for mode in ["repeat","varied"]:
            data={k:[] for k in processes}
            for i in range(10):
                for k in list(processes)[::(-1)**i]:
                    p=processes[k]
                    p.stdin.write(mode+"\n");p.stdin.flush()
                    data[k].append(json.loads(p.stdout.readline()))
                assert len({tuple(v[-1][4:]) for v in data.values()})==1
            a,b=list(data.values())[:2]
            print("MEASURE",mode,json.dumps({k:[round(st.median(row[j] for row in rows),3) for j in range(4)] for k,rows in data.items()}),flush=True)
            print("DELTA",mode,[(round(100*st.median(x[j]/y[j]-1 for x,y in zip(a,b)),3),sum(x[j]>y[j] for x,y in zip(a,b))) for j in (2,3)],a[0][4:],flush=True)
            Path("rows-"+mode+".json").write_text(json.dumps(data))
    finally:
        for p in processes.values():
            p.stdin.close();p.wait(timeout=30)

if __name__=="__main__":
    worker() if sys.argv[1]=="--worker" else main()

