"""Offline sanity checks. Run python3 code/test_sample.py from the repository root."""
import csv
import statistics
from pathlib import Path

with Path('sample.csv').open() as f:
    rows = list(csv.DictReader(f))
assert len(rows) == 12
assert [r['case'] for r in rows[:6]] == [r['case'] for r in rows[6:]]
for row in rows:
    assert row['answer'] == {'delivery':'3', 'returns':'30', 'shipping':'50'}[row['case']]
for batch, p50, p95, calls, usd in [(rows[:6],346,402,6,.00001254),(rows[6:],197.5,403,3,.00000648)]:
    latency = [int(r['elapsed_ms']) for r in batch]
    assert (statistics.median(latency),max(latency)) == (p50,p95)
    assert sum(int(r['input_tokens']) > 0 for r in batch) == calls
    amount = sum(int(r['input_tokens'])*.06+int(r['output_tokens'])*.24 for r in batch)/1e6
    assert round(amount,8) == usd
    print(batch[0]['mode'],p50,p95,calls,format(amount,'.8f'))
