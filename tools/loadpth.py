import zipfile, pickle, numpy as np, collections
DT={"FloatStorage":np.float32,"HalfStorage":np.float16,"DoubleStorage":np.float64,"LongStorage":np.int64}
def load(path):
    z=zipfile.ZipFile(path); names=z.namelist(); root=names[0].split("/")[0]
    def rebuild(storage, offset, size, stride, *a):
        dt,key=storage; buf=np.frombuffer(z.read(f"{root}/data/{key}"),dtype=dt)
        if len(size)==0: return buf[offset]
        it=np.dtype(dt).itemsize
        return np.lib.stride_tricks.as_strided(buf[offset:], shape=size, strides=[s*it for s in stride]).copy()
    class U(pickle.Unpickler):
        def find_class(self, mod, name):
            if mod=="torch._utils" and name=="_rebuild_tensor_v2": return rebuild
            if mod=="collections" and name=="OrderedDict": return collections.OrderedDict
            if mod=="torch" and name in DT: return name
            raise pickle.UnpicklingError(f"blocked {mod}.{name}")
        def persistent_load(self, pid):
            _, stype, key, loc, n = pid; return (DT[stype], key)
    return U(z.open(f"{root}/data.pkl")).load()
if __name__=="__main__":
    import sys
    d=load(sys.argv[1]); print(list(d.keys()))
    sd=d.get("params_ema") or d.get("params") or d
    for k,v in list(sd.items())[:6]+list(sd.items())[-3:]: print(k, v.shape, v.dtype)
    print(len(sd))
