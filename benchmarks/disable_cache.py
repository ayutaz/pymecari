from pathlib import Path
import sys
p=next(Path("patches").glob("0013-*"))
s=p.read_text(encoding="utf-8")
assert s.count("memo_(status()")==1
s=s.replace("memo_(status()", "memo_(false && status()")
if "filter" in sys.argv:
    s=s.replace("if (!memo_ || size()", "if (size()")
    s=s.replace("if (!memo_ || fp == 0)", "if (fp == 0)")
    s=s.replace("auto* slot = &memo_[","if (!memo_) return LookupDecoder(fp);\n++    auto* slot = &memo_[")
    s=s.replace("+1,200 @@", "+1,201 @@").replace("+49,82 @@", "+49,83 @@")
p.write_bytes(s.encode())
