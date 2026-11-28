# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Compose the frozen numeric wrappers with a diagnostic-only recording gate."""
from pathlib import Path

TAIL = "if __name__=='__main__':raise SystemExit(main())"

GATE = r'''
# Diagnostic-only gate. Both A and B retain exactly the same wrappers.
import signal
_gate_enabled=False
_gate_generation=0
_gate_ack=-1
_gate_role={'camera':0,'ingress':1,'exchange':2}[sys.argv[1]]

def _recording_signal(number,frame):
    global _gate_enabled,_gate_generation
    # No I/O, lock acquisition, product call or lifecycle action in a handler.
    if number==signal.SIGUSR1:_gate_enabled=True
    elif number==signal.SIGUSR2:_gate_enabled=False
    else:return
    _gate_generation+=1

def emit(stage,**values):
    global COUNT,_gate_ack
    if not _gate_enabled and _gate_ack==_gate_generation:return
    try:
        assert stage in ('PROBE','PAIR','ADMIT','INGRESS','CONTEXT','POST','CALIBRATION','RAW','LATEST','ASSESSMENT')
        assert all(type(v) in (int,float,bool) and math.isfinite(v) and abs(v)<2**63 for v in values.values())
        with LOCK:
            generation=_gate_generation;enabled=_gate_enabled
            if _gate_ack!=generation:
                # One closed acknowledgement at startup / each transition,
                # emitted by a normal observer call, never from the handler.
                line=json.dumps(dict(stage='PROBE',ns=time.monotonic_ns(),frame=-1,
                    role=_gate_role,enabled=enabled,generation=generation),separators=(',',':'))
                os.write(2,('VSTAGE '+line+'\n').encode());_gate_ack=generation
            if stage=='PROBE' or not enabled or COUNT>=100000:return
            COUNT+=1
            line=json.dumps(dict(stage=stage,ns=time.monotonic_ns(),generation=generation,**values),separators=(',',':'))
            os.write(2,('VSTAGE '+line+'\n').encode())
    except (OSError,ValueError,AssertionError,TypeError):pass

signal.signal(signal.SIGUSR1,_recording_signal)
signal.signal(signal.SIGUSR2,_recording_signal)
raise SystemExit(main())
'''


def compose(base):
    text = base.decode()
    if text.count(TAIL) != 1 or not text.rstrip().endswith(TAIL):
        raise ValueError('GATE_BASE_ENTRY_CHANGED')
    return (text[:text.rindex(TAIL)] + GATE).encode()


def payload(root):
    return compose((Path(root)/'vision_stage_probe.py').read_bytes())
