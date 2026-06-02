# decision-ledger

自成长式 AI 交易决策账本，按照 [@nicjiang7](https://x.com/nicjiang7) 的 1/2/3/4 框架实现。

## 1/2/3/4

1. **record**  快照每个决策（市场温度 / TA / 盘口 / 聪明钱 / 宏观 / Polymarket / 推理 / 方向+目标）。
2. **review**  到达 horizon（30m / 24h / 7d）后自动复盘，分类 correct / wrong / no-move。
3. **reflect** 错误决策反思成结构化教训（coin / RSI 区间 / 宏观 / 失败原因 / takeaway）。
4. **recall**  下次分析前回忆 top-k 相似教训注入上下文。

## Phase 1 范围

- 标的：**BTC + ETH**
- 行情：**Binance 现货 + 合约（USDT-M fapi）** 双模式
- 全部走只读公共 endpoint，**不要 API key、不下单**
- 部署目标：日本 EC2（与 btc-ai-harness 同机），SSH 22 关闭，SSM/S3 部署

## CLI（占位）

```
python -m decision_ledger record --symbol BTC --direction long --target 105000 --horizon 24h --reasoning "..."
python -m decision_ledger review
python -m decision_ledger reflect
python -m decision_ledger recall --symbol BTC -k 5
```

## Storage

- `data/decisions.jsonl` — 1️⃣ 每条决策快照
- `data/outcomes.jsonl`  — 2️⃣ 复盘结果
- `data/lessons.jsonl`   — 3️⃣ 反思后的教训
- `data/index.json`      — 4️⃣ 标签索引（tag → lesson ids）
