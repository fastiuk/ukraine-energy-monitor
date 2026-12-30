<p align="center">
  <a href="https://my.home-assistant.io/redirect/marketplace_repository/?owner=fastiuk&repository=ukraine-energy-monitor&category=integration"><img src="assets/banner.jpg" alt="Графіки відключень світла для Home Assistant"></a>
</p>

<h1 align="center">Графіки відключень світла для Home Assistant</h1>

<p align="center"><b>Коли вимкнуть світло і коли дадуть — просто на вашій панелі.</b></p>

<p align="center">
  <a href="https://my.home-assistant.io/redirect/marketplace_repository/?owner=fastiuk&repository=ukraine-energy-monitor&category=integration"><img src="https://my.home-assistant.io/badges/marketplace_repository.svg" height="40" alt="Відкрити в Marketplace вашого Home Assistant"></a>
</p>

<div align="center">

[![Marketplace](https://img.shields.io/badge/Home%20Assistant-Marketplace%20%2F%20HACS-41BDF5?logo=homeassistant&logoColor=white)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=fastiuk&repository=ukraine-energy-monitor&category=integration)
[![Встановлень](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fanalytics.home-assistant.io%2Fcustom_integrations.json&query=%24.ukraine_outages.total&label=%D0%B2%D1%81%D1%82%D0%B0%D0%BD%D0%BE%D0%B2%D0%BB%D0%B5%D0%BD%D1%8C&color=41BDF5&logo=homeassistant&logoColor=white)](https://analytics.home-assistant.io)
[![Release](https://img.shields.io/github/v/release/fastiuk/ukraine-energy-monitor?sort=semver&label=%D0%B2%D0%B5%D1%80%D1%81%D1%96%D1%8F&logo=github&logoColor=white)](https://github.com/fastiuk/ukraine-energy-monitor/releases)
[![Sources](https://img.shields.io/github/actions/workflow/status/fastiuk/ukraine-energy-monitor/sources.yml?branch=main&label=%D0%B4%D0%B6%D0%B5%D1%80%D0%B5%D0%BB%D0%B0)](https://github.com/fastiuk/ukraine-energy-monitor/actions/workflows/sources.yml)
[![Tests](https://img.shields.io/github/actions/workflow/status/fastiuk/ukraine-energy-monitor/tests.yml?branch=main&label=%D1%82%D0%B5%D1%81%D1%82%D0%B8)](https://github.com/fastiuk/ukraine-energy-monitor/actions/workflows/tests.yml)
[![Validate](https://img.shields.io/github/actions/workflow/status/fastiuk/ukraine-energy-monitor/validate.yml?branch=main&label=HACS%20%2B%20hassfest)](https://github.com/fastiuk/ukraine-energy-monitor/actions/workflows/validate.yml)
[![License](https://img.shields.io/github/license/fastiuk/ukraine-energy-monitor?label=%D0%BB%D1%96%D1%86%D0%B5%D0%BD%D0%B7%D1%96%D1%8F)](LICENSE)

</div>

Інтеграція для Home Assistant, яка сама бере графік погодинних відключень вашого обленерго, ДТЕК чи
YASNO. Охоплює **Київ і 20 областей** (22 оператори) і є в каталозі **Marketplace**, вбудованому в
Home Assistant (раніше HACS).

- ⚡ **Світло зараз** і відлік до вимкнення чи увімкнення
- 📅 **Графік на сьогодні й завтра**: на картці, в календарі й сенсорах
- 🔔 **Сповіщення**: перед відключенням, коли світло мають дати, коли графік змінили
- 🤖 **Автоматизації**: зарядити павербанк, підігріти бойлер, вимкнути техніку заздалегідь
- 🏠 **Черга за адресою**, якщо ви її не знаєте (для 10 операторів)
- 🔓 **Без реєстрації, ключів і особового рахунку**

<p align="center">
  <picture><source media="(prefers-color-scheme: dark)" srcset="assets/card-dark.png"><img src="assets/card-light.png" width="395" align="top" alt="Картка однієї черги: немає світла, увімкнуть о 15:30, графік на сьогодні й завтра"></picture>
  <picture><source media="(prefers-color-scheme: dark)" srcset="assets/card-queues-dark.png"><img src="assets/card-queues-light.png" width="395" align="top" alt="Картка кількох черг: п'ять черг різних областей одним списком"></picture>
</p>

## Встановлення

1. **[Відкрийте інтеграцію у своєму Home Assistant](https://my.home-assistant.io/redirect/marketplace_repository/?owner=fastiuk&repository=ukraine-energy-monitor&category=integration)** і натисніть «Завантажити».
   Або знайдіть «Графіки відключень світла» вручну: **Налаштування → Marketplace** (Home Assistant
   2026.11 і новіші) чи **HACS** (старіші).
2. **[Додайте інтеграцію](https://my.home-assistant.io/redirect/config_flow_start/?domain=ukraine_outages)**:
   оберіть область і чергу — зі списку або за адресою. Для кількох черг додайте її кілька разів.
3. Оновіть сторінку браузера й додайте картку: **Редагувати панель → Додати картку → Графік відключень**.

Перезапускати Home Assistant після встановлення не треба. Перезапуск потрібен лише для оновлень: так
влаштований Home Assistant, і він сам про це нагадає.

<details>
<summary>Встановити вручну та інші подробиці</summary>

- Без Marketplace і HACS: скопіюйте `custom_components/ukraine_outages` у `config/custom_components/` і
  перезапустіть Home Assistant.
- Потрібен Home Assistant 2025.8 або новіший.
- Графік перевіряється кожні 5 хвилин; інтервал змінюється в параметрах інтеграції (не частіше, ніж
  дозволяє джерело).
- Тернопільобленерго віддає графік лише для конкретної адреси, тож його черга додається тільки пошуком
  за адресою; адреса зберігається в налаштуваннях інтеграції.

</details>

<details>
<summary>🇬🇧 In English</summary>

**Ukraine Power Outages** shows scheduled power outages of Ukrainian grid operators in Home Assistant:
power now with a countdown, today's and tomorrow's schedule on a card and in a calendar, sensors, an event
when the schedule changes, and a notification blueprint. It covers Kyiv and 20 oblasts (22 operators), needs
no account or API key, and its interface is in Ukrainian and English.

Install it from the Marketplace (Home Assistant 2026.11 and later) or HACS: search for “Ukraine Power Outages”
or [open it in your Home Assistant](https://my.home-assistant.io/redirect/marketplace_repository/?owner=fastiuk&repository=ukraine-energy-monitor&category=integration).
Then add the integration and refresh the page to see the card. No restart is needed; only updates need one.

</details>

## Області та джерела

<!-- sources table: generated by ua_outages.status.readme_table() -->
| Область | &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;Стан&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; | Джерело | Резерв | 🔎 | Оператор |
|---|:---:|---|---|:---:|---|
| м. Київ | [![dtek-kem](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/dtek-kem.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[API](https://app.yasno.ua/api/blackout-service/public/shutdowns/regions/25/dsos/902/planned-outages) | ❌&nbsp;[дзеркало](https://github.com/uapowerguardkit/outage-data-ua) | 🔎 | ДТЕК Київські електромережі |
| АР Крим | ![crimea](https://img.shields.io/badge/-%D1%82%D0%B8%D0%BC%D1%87%D0%B0%D1%81%D0%BE%D0%B2%D0%BE%20%D0%BE%D0%BA%D1%83%D0%BF%D0%BE%D0%B2%D0%B0%D0%BD%D0%B0-0057b7) | — | — |  | — |
| Київська | [![dtek-krem](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/dtek-krem.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ❌&nbsp;[дзеркало](https://github.com/uapowerguardkit/outage-data-ua) | — |  | ДТЕК Київські регіональні електромережі |
| Вінницька | ![vinnytsia-oe](https://img.shields.io/badge/-%D0%BD%D0%B5%D0%B4%D0%BE%D1%81%D1%82%D1%83%D0%BF%D0%BD%D0%BE-lightgrey) | — | — |  | Вінницяобленерго |
| Волинська | [![volyn-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/volyn-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[картинка](https://api-voe-poweron.inneti.net/api/options?option_key%5B%5D=pw_gpv_image_today&option_key%5B%5D=pw_gpv_image_tomorrow) | — |  | Волиньобленерго |
| Дніпропетровська · ДТЕК | [![dtek-dnem](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/dtek-dnem.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[API](https://app.yasno.ua/api/blackout-service/public/shutdowns/regions/3/dsos/301/planned-outages) | ✅&nbsp;[сайт](https://www.dtek-dnem.com.ua/ua/shutdowns)<br>❌&nbsp;[дзеркало](https://github.com/uapowerguardkit/outage-data-ua) | 🔎 | ДТЕК Дніпровські електромережі |
| Дніпропетровська · ЦЕК | [![cek](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/cek.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[API](https://app.yasno.ua/api/blackout-service/public/shutdowns/regions/3/dsos/303/planned-outages) | ✅&nbsp;[сайт](https://www.dtek-dnem.com.ua/ua/shutdowns)<br>❌&nbsp;[дзеркало](https://github.com/uapowerguardkit/outage-data-ua) | 🔎 | Центральна енергетична компанія \(ЦЕК\) |
| Донецька | ![dtek-dem](https://img.shields.io/badge/-%D0%BD%D0%B5%20%D0%BF%D1%83%D0%B1%D0%BB%D1%96%D0%BA%D1%83%D1%94-lightgrey) | — | — |  | ДТЕК Донецькі електромережі |
| Житомирська | [![zhytomyr-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/zhytomyr-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[сайт](https://www.ztoe.com.ua/unhooking-search.php) | ❌&nbsp;[дзеркало](https://github.com/uapowerguardkit/outage-data-ua) | 🔎 | Житомиробленерго |
| Закарпатська | [![zakarpattia-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/zakarpattia-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[картинка](https://api-outage-zakarpat-energy.inneti.net/api/options?option_key%5B%5D=pw_gpv_image_today&option_key%5B%5D=pw_gpv_image_tomorrow) | — |  | Закарпаттяобленерго |
| Запорізька | [![zaporizhzhia-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/zaporizhzhia-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[сайт](https://www.zoe.com.ua/outage/) | — |  | Запоріжжяобленерго |
| Івано-Франківська | [![prykarpattia-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/prykarpattia-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[API](https://be-svitlo.oe.if.ua/schedule-by-queue?queue=1.1) | — | 🔎 | Прикарпаттяобленерго |
| Кіровоградська | [![kirovohrad-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/kirovohrad-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[Telegram](https://t.me/s/SvitloKropyvnytskyiMisto) | ✅&nbsp;[Telegram](https://t.me/s/SvitloOleksandriyskohoRaionu) |  | Кіровоградобленерго |
| Луганська | ![luhansk-leo](https://img.shields.io/badge/-%D0%BD%D0%B5%20%D0%BF%D1%83%D0%B1%D0%BB%D1%96%D0%BA%D1%83%D1%94-lightgrey) | — | — |  | Луганське енергетичне об'єднання |
| Львівська | [![lviv-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/lviv-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[API](https://api.loe.lviv.ua/api/menus?page=1&type=photo-grafic) | — | 🔎 | Львівобленерго |
| Миколаївська | [![mykolaiv-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/mykolaiv-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[API](https://off.energy.mk.ua/api/v2/schedule/active) | — | 🔎 | Миколаївобленерго |
| Одеська | [![dtek-oem](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/dtek-oem.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[сайт](https://www.dtek-oem.com.ua/ua/shutdowns) | ❌&nbsp;[дзеркало](https://github.com/uapowerguardkit/outage-data-ua) |  | ДТЕК Одеські електромережі |
| Полтавська | [![poltava-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/poltava-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[сайт](https://www.poe.pl.ua/disconnection/power-outages/) | — | 🔎 | Полтаваобленерго |
| Рівненська | [![rivne-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/rivne-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[сайт](https://www.roe.vsei.ua/disconnections) | — |  | Рівнеобленерго |
| Сумська | [![sumy-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/sumy-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[картинка](https://www.soe.com.ua/press-service/news) | — |  | Сумиобленерго |
| Тернопільська | [![ternopil-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/ternopil-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[API](https://poweron.toe.com.ua) | — | 🔎 | Тернопільобленерго |
| Харківська | [![kharkiv-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/kharkiv-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[Telegram](https://t.me/s/kharkivenergy) | ✅&nbsp;[сайт](https://oblenergo.kharkiv.ua/uk/rss.xml) |  | Харківобленерго |
| Херсонська | ![kherson-oe](https://img.shields.io/badge/-%D0%BD%D0%B5%D0%B4%D0%BE%D1%81%D1%82%D1%83%D0%BF%D0%BD%D0%BE-lightgrey) | — | — |  | Херсонобленерго |
| Хмельницька | [![khmelnytskyi-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/khmelnytskyi-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[сайт](https://hoe.com.ua/post/novini-kompaniji) | — | 🔎 | Хмельницькобленерго |
| Черкаська | [![cherkasy-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/cherkasy-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[API](https://www.cherkasyoblenergo.com/api/v1/posts/main?lang=uk&limit=200) | — |  | Черкасиобленерго |
| Чернівецька | [![chernivtsi-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/chernivtsi-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[сайт](https://oblenergo.cv.ua/shutdowns/) | — |  | Чернівціобленерго |
| Чернігівська | [![chernihiv-oe](https://raw.githubusercontent.com/fastiuk/ukraine-energy-monitor-status/main/chernihiv-oe.svg)](https://github.com/fastiuk/ukraine-energy-monitor-status#readme) | ✅&nbsp;[Telegram](https://t.me/s/chernigivoblenergo) | — |  | Чернігівобленерго |
| м. Севастополь | ![sevastopol](https://img.shields.io/badge/-%D1%82%D0%B8%D0%BC%D1%87%D0%B0%D1%81%D0%BE%D0%B2%D0%BE%20%D0%BE%D0%BA%D1%83%D0%BF%D0%BE%D0%B2%D0%B0%D0%BD%D0%B0-0057b7) | — | — |  | — |
<!-- end of sources table -->

✅ офіційне джерело: сайт, API чи Telegram-канал самого оператора · ❌ неофіційне відкрите дзеркало ·
🔎 чергу можна знайти за адресою

Стан оновлюється сам: сервер в Україні перевіряє кожне джерело кожні кілька хвилин
([докладно](https://github.com/fastiuk/ukraine-energy-monitor-status#readme)). АР Крим і Севастополь тут, щоб
кожен знайшов свій дім: графіки будуть після повернення додому 🇺🇦

<details>
<summary>Що означає стан</summary>

| Стан | |
|---|---|
| працює | основне джерело відповідає |
| працює (резервне джерело) | основне не відповідає, графік береться із запасного |
| не працює | жодне джерело не відповідає приблизно 30 хвилин |
| заблоковано захистом сайту | сайт закрився від автоматичних запитів |
| не публікує, недоступно | графіка, який може прочитати програма, немає |

Захист сайтів від ботів не обходимо: якщо сайт закритий від програм, графік береться з відкритого дзеркала
[outage-data-ua](https://github.com/uapowerguardkit/outage-data-ua). Як читається кожен оператор —
[docs/SOURCES.md](docs/SOURCES.md).

</details>

## Картка

Встановлювати окремо нічого не треба. Картка показує, чи є світло за графіком, відлік, графік на сьогодні й
завтра півгодинними клітинками (можливі відключення заштриховані) і попередження, коли джерело не
відповідає. Кілька черг в одній картці стають компактними рядками. Налаштовується у візуальному редакторі
або в YAML:

```yaml
type: custom:ukraine-outages-card
devices:
  - 0123456789abcdef0123456789abcdef   # ідентифікатор пристрою; візуальний редактор підставить сам
title: Мої черги          # необов'язково
show_tomorrow: true       # необов'язково
```

Картки не видно одразу після встановлення чи оновлення? Оновіть сторінку браузера.

## Сповіщення й автоматизації

<a href="https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffastiuk%2Fukraine-energy-monitor%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fukraine_outages%2Fnotifications.yaml"><img src="https://my.home-assistant.io/badges/blueprint_import.svg" height="36" alt="Імпортувати blueprint сповіщень"></a>

Готовий [blueprint](blueprints/automation/ukraine_outages/notifications.yaml) надсилає сповіщення: за N хвилин до
відключення, коли воно почалося й закінчилося, коли опублікували графік на день і коли його змінили. Кожне
вмикається окремо. У «Надіслати» додайте свої дії (`notify.mobile_app_…`, Telegram тощо) з `{{ title }}` і
`{{ message }}`.

Своя автоматизація, наприклад зарядити павербанк за годину до відключення:

```yaml
automation:
  - alias: "Зарядити павербанк перед відключенням"
    triggers:
      - trigger: calendar
        event: start
        offset: "-01:00:00"
        entity_id: calendar.m_kiiv_grupa_19_1_outage_schedule
    actions:
      - action: switch.turn_on
        target:
          entity_id: switch.powerbank_charger
```

## Сутності

Кожна черга — окремий пристрій:

| Сутність | Що показує |
|---|---|
| **Відключення зараз** | увімкнено, поки триває відключення за графіком; інтервали на сьогодні й завтра — в атрибутах |
| **Наступне відключення** | коли почнеться наступне відключення |
| **Увімкнення світла** | коли мають дати світло |
| **Без світла сьогодні** | скільки годин без світла сьогодні за графіком |
| **Графік відключень** | календар, де кожне відключення — подія |
| **Графік** | подія: оператор опублікував графік на день або змінив його |

<details>
<summary>Усі сутності й атрибути</summary>

| Сутність | |
|---|---|
| `binary_sensor` «Відключення зараз» | атрибути `today` / `tomorrow` — інтервали текстом, `today_possible` / `tomorrow_possible` — можливі відключення (`null`, поки день не опубліковано); `emergency` — сьогодні діють аварійні відключення |
| `binary_sensor` «Можливе відключення зараз» | для операторів, що публікують «можливі» відключення (вимкнена за замовчуванням) |
| `calendar` «Графік відключень» | можливі відключення позначені; відключення через північ — одна подія |
| `sensor` «Наступне відключення» | час початку наступного відключення |
| `sensor` «Увімкнення світла» | кінець поточного або наступного відключення |
| `sensor` «Без світла сьогодні» | години без світла сьогодні за графіком |
| `event` «Графік» | `schedule_published` або `schedule_changed`; атрибути `day` (`today` / `tomorrow`), `date`, `outages`, `possible` (`null`, коли годин немає), `emergency`, а для змін ще `previous` і `previous_possible` |
| `sensor` «Графік оновлено» | коли оператор востаннє оновив графік (діагностика) |
| `sensor` «Джерело даних» | з якого джерела прийшли дані (діагностика, вимкнена за замовчуванням) |
| `binary_sensor` «Джерело відповідає» | чи відповіло джерело під час останнього опитування (діагностика); атрибути `last_success`, `failing_since`, `last_error` |

Під час аварійних (екстрених) відключень графік не діє, тож годин немає: «Відключення зараз» і сенсори часу
показують «Невідомо», календар порожній, а картка пише «Аварійні відключення».

Стан змінюється рівно на межах відключень, а не лише після чергового опитування. Якщо сайт оператора
недоступний, сутності показують останній відомий графік. Кілька черг одного оператора опитують його сайт
один раз.

</details>

<details>
<summary>Повідомлення в Repairs</summary>

Угорі сторінки **Налаштування** інтеграція повідомляє, коли:

- джерело оператора не відповідає понад 3 години (зникає саме, щойно джерело відповіло);
- адреса перейшла в іншу чергу: інтеграція вже стежить за новою чергою й перейменувала пристрій, а
  повідомлення нагадує перевірити автоматизації, що згадують стару;
- оператор змінив нумерацію черг (ДТЕК ДнЕМ з 26.11.2026 — 18 черг 1.1–18.1 замість 1.1–6.2): запис,
  створений раніше, просить перевірити чергу за адресою (якщо вона ваша — підтвердіть); черга, якої більше
  немає, — помилка в Repairs, а сутності запису недоступні (а не «світло є»).

</details>

## Допомога проєкту

- Щось не так або бракує вашого обленерго? [Напишіть в Issues](https://github.com/fastiuk/ukraine-energy-monitor/issues).
- Подобається? Поставте ⭐: так проєкт легше знайти іншим.
- Хочете долучитися або взяти Python-бібліотеку `ua_outages` для свого проєкту?
  [Для розробників](docs/DEVELOPMENT.md) · [Архітектура](docs/ARCHITECTURE.md) · [Джерела](docs/SOURCES.md)

Проєкт неофіційний. Ліцензія [MIT](LICENSE); дані графіків належать операторам систем розподілу.

## Telegram-бот

[![Telegram](https://img.shields.io/badge/Telegram-@grafik__ua__bot-26A5E4?logo=telegram&logoColor=white)](https://t.me/grafik_ua_bot)

Немає Home Assistant? Ті самі графіки надсилає бот [@grafik_ua_bot](https://t.me/grafik_ua_bot): оберіть чергу, і
він попередить перед відключенням та напише, коли графік змінять.
