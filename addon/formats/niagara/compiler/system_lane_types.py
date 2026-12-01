"""Map verified Rebirth Materia system datasets to VM lanes.

Supply the bounded System capture and metadata, and optionally a JSON dump made
by rebirth_system_vm.py. The layout and type identifiers are sample-specific.
SpawnInfo field names follow UE 4.27's FNiagaraSpawnInfo declaration; enum type
labels are inferred from variable names. Stored component totals are checked.
"""


TYPES = {
    'aa067f8f': [('float', '')],
    'ac5e1105': [('float', '.X'), ('float', '.Y')],
    '3541b28b': [('float', '.X'), ('float', '.Y'), ('float', '.Z')],
    '1cd205e2': [('int', '')],
    '6d58c895': [('int', '')],
    'b4805021': [('int', '')],
    'b2b33c41': [('int', '')],
    '61459533': [('int', '.Count'), ('float', '.InterpStartDt'),
                 ('float', '.IntervalDt'), ('int', '.SpawnGroup')],
}
