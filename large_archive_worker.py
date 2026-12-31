"""Isolated file-reader process. Never execute submitted content or retain bytes."""
import json
import sys
try:
    import resource
except ImportError:
    resource=None
if resource is not None:
    resource.setrlimit(resource.RLIMIT_AS,(256*1024**2,256*1024**2))
    resource.setrlimit(resource.RLIMIT_CPU,(110,110))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
from checker import _classify_member
from large_archive import scan_path
if __name__=='__main__':
    r=scan_path(sys.argv[1],sys.argv[2],classify=_classify_member,disk_budget=int(sys.argv[3]))
    print(json.dumps({key:(sorted(value) if isinstance(value,set) else value) for key,value in vars(r).items() if key!='deadline'},ensure_ascii=True))
