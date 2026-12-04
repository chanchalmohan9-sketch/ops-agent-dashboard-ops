# Ops Agent – starter project (Claude Agent SDK)

A daily operations agent for an e-commerce warehouse. It covers inventory reorders, delivery routes, warehouse slotting, staff gaps and fleet issues.

## Files
| File | Role |
|---|---|
| `data/*.csv` | Sample data. Replace it with your own exports from your ERP/WMS or with Excel sheets. |
| `ops_logic.py` | The "hands": plain-Python math (reorder point, EOQ, 2-opt routing, ABC slotting, staffing, fleet checks) |
| `agent.py` | The "brain": wraps the functions as tools Claude can call, plus rules and report format |

## Run
```bash
pip install claude-agent-sdk
export ANTHROPIC_API_KEY=sk-ant-...        # get one at console.anthropic.com
python ops_logic.py                        # test the math, no AI, free
python agent.py                            # full morning briefing -> daily_briefing.md
python agent.py "Rahul is sick tomorrow and we expect 120 morning orders. What do I do?"
```

## Exercises (do in order)
1. Change `on_hand` for SKU-002 to 50 and rerun. Does the agent flag it?
2. Add a new tool `supplier_lookup(sku)` that reads a `suppliers.csv`.
3. Add a time-window rule: AM orders must be delivered before PM orders.
4. Replace straight-line distance with a road-distance API.
5. Schedule `python agent.py` every morning at 7:00 with cron or Windows Task Scheduler.
6. Add a human-approval step before any purchase order is "sent".
