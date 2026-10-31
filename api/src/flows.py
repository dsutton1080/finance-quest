"""Shared flow override vocabulary and sign constraints."""
OVERRIDABLE_FLOWS = frozenset({'spending', 'income', 'other_inflow', 'internal', 'investment', 'external_transfer_out'})
FLOW_LABELS = {'spending': 'Spending', 'income': 'Income', 'other_inflow': 'Other money in', 'internal': 'Transfer between own accounts', 'investment': 'Investment', 'external_transfer_out': 'Transfer out'}

def compatible(flow, amount):
    return flow in OVERRIDABLE_FLOWS and (amount < 0 if flow in ('income', 'other_inflow') else amount > 0 if flow in ('investment', 'external_transfer_out') else True)
