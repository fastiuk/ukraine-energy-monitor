# Для розробників

Python-бібліотека `ua_outages`, на якій працюють інтеграція для Home Assistant і Telegram-бот:
бере графіки з сайтів обленерго, ДТЕК і YASNO, розбирає їх в одну модель і знаходить чергу за адресою.

## Бібліотека `ua_outages`

```bash
pip install "ukraine-energy-monitor @ https://github.com/fastiuk/ukraine-energy-monitor/archive/refs/tags/v0.7.17.tar.gz"
```

```python
import asyncio

from ua_outages import Fetcher, current_outage, next_outage, now_kyiv, operator
from ua_outages.http import new_session


async def main() -> None:
    kyiv = operator("dtek-kem")
    source = kyiv.sources[0]
    async with new_session() as session:
        schedules = await source.fetch(Fetcher(session, source.hosts), now_kyiv())
    days, now = list(schedules.values()), now_kyiv()
    print("зараз:", current_outage(days, "19.1", now))
    print("наступне:", next_outage(days, "19.1", now))


asyncio.run(main())
```

Ще є реєстр усіх регіонів і операторів (`ua_outages.REGIONS`, `OPERATORS`), пошук черги за
адресою (`Operator.lookup`) і `diff_schedules` / `merge_schedules`, щоб знаходити зміни між двома
завантаженнями.

Відповіді сайтів — недовірені дані: запити лише до оголошених хостів джерела, обмеження розміру й
часу відповіді, розбір лінійний за часом, жоден текст із джерела не стає розміткою.

## Структура

- `src/ua_outages` — моделі, джерела (по модулю на тип сайту), пошук за адресою, реєстр регіонів;
- `custom_components/ukraine_outages` — інтеграція для Home Assistant з власною копією
  `ua_outages` (тест `tests/test_vendored_core.py` стежить, щоб копія не відставала);
  картка — `custom_components/ukraine_outages/frontend`;
- `blueprints/automation/ukraine_outages` — blueprint сповіщень;
- `scripts/source_status.py` — перевірка джерел (`ua_outages.status`), та сама, що публікує бот.
- [ARCHITECTURE.md](ARCHITECTURE.md) — як влаштована бібліотека: схема потоку даних і діаграма класів.

## Розробка

```bash
uv sync
uv run pytest
LIVE=1 uv run pytest tests/test_live.py      # запити до справжніх джерел
uv run python scripts/source_status.py       # статус кожного оператора
```

Тести Home Assistant запускаються в окремому середовищі (HA вимагає Python 3.14 і свої версії
залежностей):

```bash
uv run --isolated --no-project --python 3.14 \
  --with pytest-homeassistant-custom-component==0.13.373 \
  pytest tests/ha -o asyncio_mode=auto
```

Після змін у `src/ua_outages` оновіть копію:

```bash
rm -rf custom_components/ukraine_outages/ua_outages && cp -R src/ua_outages custom_components/ukraine_outages/ua_outages
```

### CI

| Workflow | Коли | Що робить |
|---|---|---|
| `Tests` | кожен push, PR, щодня | тести ядра (Python 3.13) і інтеграції HA (Python 3.14); щодня ще й з найновішою версією HA |
| `Sources` | push у `main`, кожні 3 год, щодня | перевірка кожного оператора з-за кордону (сайти, що відповідають лише з України, пропускаються); щодня — детальні живі тести й адресні довідники. Бейджі публікує бот |
| `Validate` | кожен push, PR, щодня | перевірки HACS і hassfest |

Про падіння запланованих запусків GitHub повідомляє листом. Якщо в репозиторії 60 днів не було
комітів, GitHub вимикає заплановані запуски — їх треба ввімкнути знову у вкладці Actions.

### Випуск версії

Оновіть номер у `pyproject.toml`, `uv.lock`, `custom_components/ukraine_outages/manifest.json`, `USER_AGENT`
(`src/ua_outages/http.py` і копія в інтеграції) та в команді `pip install` вище, закомітьте, створіть
тег `vX.Y.Z` і GitHub Release. Marketplace показує README з останнього релізу, а не з `main`.

Знімки картки й банер у `assets/` зроблено зі справжнього Home Assistant (світла й темна теми).
