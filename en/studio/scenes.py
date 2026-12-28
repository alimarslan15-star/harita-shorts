import re
_src=open("blocks.py").read()
_h,*_b=re.split(r"(?m)^(?=# \w+ .*-{6,}$)",_src)
exec(_h)
for _x in _b:
    _n=dict(globals());exec(compile(_x,"blocks","exec"),_n)
    globals().update({k:v for k,v in _n.items() if not k.startswith('_')})
