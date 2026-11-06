"""Numerical comparison and conservative descriptive benchmark statistics."""
import math
import struct
import statistics
from .project import TYPES
from .resources import fields,stride,category

def compare(reference: bytes, candidate: bytes, dtype: str, rules: dict) -> dict:
    scalar_bytes=struct.calcsize(TYPES[dtype])
    if len(reference)!=len(candidate) or len(reference)%scalar_bytes:
        return {"passed":False,"reason":"byte_length", "reference_bytes":len(reference),"candidate_bytes":len(candidate)}
    fmt="<"+TYPES[dtype]; failures=0; max_abs=0.; max_rel=0.; first=[]
    for index, (a,b) in enumerate(zip(struct.iter_unpack(fmt,reference),struct.iter_unpack(fmt,candidate))):
        a,b=a[0],b[0]
        if not dtype.startswith('float'): ok=a==b; absolute=abs(a-b); relative=absolute/max(abs(a),1)
        elif not math.isfinite(a) or not math.isfinite(b):
            ok=rules["nonfinite"]=="same" and ((math.isnan(a) and math.isnan(b)) or a==b)
            absolute=0 if ok else math.inf; relative=absolute
        else:
            absolute=abs(a-b); relative=absolute/abs(a) if a else (0 if not absolute else math.inf)
            ok=absolute <= rules["absolute"] + rules["relative"]*abs(a)
        max_abs=max(max_abs,absolute); max_rel=max(max_rel,relative)
        if not ok:
            failures+=1
            if len(first)<8: first.append({"index":index,"reference":repr(a),"actual":repr(b)})
    def finite(x): return x if math.isfinite(x) else str(x)
    return {"passed":failures==0,"elements":len(reference)//scalar_bytes,"failed_elements":failures,
            "max_absolute":finite(max_abs),"max_relative":finite(max_rel),"first_mismatches":first}

def compare_resource(reference,candidate,resource,rules):
    layout=fields(resource)
    if resource.get('dtype')!='struct': return compare(reference,candidate,layout[0]['dtype'],rules)
    size=stride(resource)
    if len(reference)!=len(candidate) or len(reference)%size: return {'passed':False,'reason':'byte_length'}
    checks={}
    for field in layout:
        offset=field['offset']; length=struct.calcsize(TYPES[field['dtype']])*field.get('components',1)
        extract=lambda data:b''.join(data[i+offset:i+offset+length] for i in range(0,len(data),size))
        checks[field['name']]=compare(extract(reference),extract(candidate),field['dtype'],rules)
    return {'passed':all(v['passed'] for v in checks.values()),'records':len(reference)//size,'fields':checks,'padding':'ignored; field offsets/types are compared'}

def stats(samples: list[float], max_cv: float) -> dict:
    if not samples or any(not math.isfinite(v) or v<0 for v in samples): raise ValueError("Invalid GPU timestamps")
    mean=statistics.mean(samples); stdev=statistics.stdev(samples) if len(samples)>1 else 0
    ordered=sorted(samples); under_resolution=any(v==0 for v in samples); cv=stdev/mean if mean else None
    return {"n":len(samples),"median_us":statistics.median(samples),"mean_us":mean,
            "min_us":min(samples),"max_us":max(samples),"p95_us":ordered[math.ceil(.95*len(ordered))-1],
            "stdev_us":stdev,"cv":cv,"unstable":under_resolution or cv>max_cv,"under_resolution":under_resolution,"samples_us":samples}

def paired_result(rounds: list[dict], minimum_gain: float, max_cv: float, *, binary_identical=False) -> dict:
    if binary_identical:
        measured=paired_result(rounds,minimum_gain,max_cv)
        return {**measured,'speedup':None,'gain_fraction':None,'improved':False,'comparable':False,'binary_identical':True,
                'criterion':'identical compiled program; raw timing differences cannot establish an optimization gain'}
    if any(r[k].get('under_resolution',False) or r[k]['median_us']<=0 for r in rounds for k in ('baseline','candidate')):
        return {'rounds':rounds,'speedup':None,'gain_fraction':None,'paired_ratio_cv':None,'unstable':True,'improved':False,
                'comparable':False,'criterion':'zero GPU timestamp deltas are below measurable resolution; no speedup can be concluded'}
    ratios=[r["baseline"]["median_us"]/r["candidate"]["median_us"] for r in rounds]
    unstable=any(r[k]["unstable"] for r in rounds for k in ("baseline","candidate"))
    ratio_cv=statistics.stdev(ratios)/statistics.mean(ratios) if len(ratios)>1 else 0
    unstable=unstable or ratio_cv>max_cv
    gain=1-1/statistics.median(ratios)
    # Each paired round must pass, preventing a lone fast run from being advertised.
    improved=not unstable and all(1-1/r>=minimum_gain for r in ratios)
    return {"rounds":rounds,"speedup":statistics.median(ratios),"gain_fraction":gain,
            "paired_ratio_cv":ratio_cv,"unstable":unstable,"improved":improved,
            "criterion":"every alternating paired round exceeds min_gain; all CVs below max_cv"}
