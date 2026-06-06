# Smart Bybit Trading System

Автоматизированный Python 3.11+ бот для Bybit USDT Perpetual Futures с EMA/RSI/ADX/ATR стратегией, риск-менеджментом, Telegram-панелью, backtest и grid optimizer.

**Предупреждение:** Фьючерсная торговля связана с высоким риском. Возможна потеря капитала.

## Что реализовано

- Получение OHLCV через Bybit V5 Kline API для `linear` USDT perpetual markets.
- Индикаторы: EMA 9/21, RSI 14, ADX 14, ATR 14.
- Сигналы `LONG`, `SHORT`, `NO_TRADE`.
- Фильтр боковика: `ADX < 20` и низкий `ATR%`.
- Риск на сделку 3-8%, дневной лимит убытка 20%, лимит просадки 40%, максимум 1 открытая позиция.
- Break-even при `+2R`, partial take-profit 30-50% при `+4R`, ATR trailing stop.
- Paper/testnet по умолчанию, live mode только при явном `PAPER_TRADING=false`.
- SQLite восстановление открытой позиции после перезапуска.
- Telegram-команды: `/start_bot`, `/stop_bot`, `/status`, `/balance`, `/set_risk X`, `/set_leverage X`, `/force_close`.
- Backtest с комиссиями, проскальзыванием и плечом.
- Grid optimizer: ATR multiplier, RSI thresholds, ADX filter.
- Docker deployment с `restart: unless-stopped`.

## Быстрый старт

1. Заполните `.env`.
2. Для безопасной проверки оставьте:

```env
BYBIT_TESTNET=true
PAPER_TRADING=true
```

3. Запуск локально:

```bash
pip install -r requirements.txt
python -m app.main
```

4. Запуск через Docker:

```bash
docker compose -f docker/docker-compose.yml up -d --build
```

Если `AUTO_START=false`, бот ждёт команду Telegram `/start_bot`. Если Telegram не настроен, выставьте `AUTO_START=true`.

## Реальная торговля

Перед mainnet:

- Прогоните backtest минимум на 1-2 года данных.
- Прогоните paper trading.
- Прогоните Bybit testnet.
- Создайте API key с минимальными правами и без withdrawal permissions.
- Убедитесь, что `.env` не коммитится.

Live/testnet order execution включается только так:

```env
PAPER_TRADING=false
BYBIT_TESTNET=true
BYBIT_API_KEY=...
BYBIT_API_SECRET=...
```

Для mainnet дополнительно:

```env
BYBIT_TESTNET=false
```

## Backtest

CSV должен содержать `timestamp,open,high,low,close,volume`.

```bash
python -m app.backtest data/BTCUSDT_15m.csv --symbol BTCUSDT
```

Метрики: `win_rate`, `profit_factor`, `max_drawdown`, `average_return`, `net_profit`.

## Optimizer

```bash
python -m app.optimizer data/BTCUSDT_15m.csv --symbol BTCUSDT --top 10
```

Диапазоны перебора:

- ATR multiplier: `1.5-3.0`
- RSI long threshold: `25-40`
- RSI short threshold: `60-75`
- ADX filter: `18-30`

## Bybit API

Реализация ориентирована на официальную Bybit V5 документацию:

- [Get Kline](https://bybit-exchange.github.io/docs/v5/market/kline)
- [Place Order](https://bybit-exchange.github.io/docs/v5/order/create-order)
- [Rate Limit Rules](https://bybit-exchange.github.io/docs/v5/rate-limit)

## Структура

```text
app/
  main.py
  exchange.py
  strategy.py
  indicators.py
  risk_manager.py
  position_manager.py
  telegram_bot.py
  backtest.py
  optimizer.py
  config.py
  logger.py
  models.py
  storage.py
data/
  trades.db
  logs/
docker/
  Dockerfile
  docker-compose.yml
```

