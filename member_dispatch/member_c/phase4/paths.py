from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
PHASE3=HERE.parent/"phase3"
PHASE3_RESULTS=PHASE3/"results"/"enhanced_v1"
sys.path.insert(0,str(PHASE3))
