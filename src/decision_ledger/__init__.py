"""decision-ledger: 自成长式 AI 交易决策账本。

按照钻子(@nicjiang7) 1/2/3/4 框架实现：
  1. record  — 决策快照（含市场温度/TA/盘口/聪明钱/宏观/Polymarket/推理）
  2. review  — 时间窗复盘（30m/24h/7d）
  3. reflect — 错误决策自反思成结构化教训
  4. recall  — 下次决策前注入 top-k 相似教训

Phase 1：BTC + ETH，Binance 现货+合约双模，只读公共 endpoint。
"""

__version__ = "0.1.0"
