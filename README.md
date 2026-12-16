![Python](https://img.shields.io/badge/python-v3.10-blue)
![Style](https://img.shields.io/badge/style-flake8-blue)
![Coverage](https://raw.githubusercontent.com/roaddust2/helpdeskgram-bot-mock/python-coverage-comment-action-data/badge.svg)

[**Telegram bot DEMO**](https://t.me/helpdeskgram_demo_bot)  
Deployed with [**Railway**](https://railway.com?referralCode=iG3x6V)

# Jira Mock Service for helpdeskgram-bot | Мок-сервис Jira для helpdeskgram-bot

**EN:** This is a simple **Flask** mock service that imitates **Jira Server** for [**helpdeskgram-bot**](https://github.com/roaddust2/helpdeskgram-bot) demo and local development.
It accepts issues, attachments and comments requests from the bot, walks every issue through the Jira statuses the bot understands and sends Jira-like webhooks back to the bot.

**RU:** Это простой **Flask** мок-сервис, который имитирует **Jira Server** для демонстрации и локальной разработки [**helpdeskgram-bot**](https://github.com/roaddust2/helpdeskgram-bot).
Он принимает от бота запросы на создание задач, загрузку вложений и получение комментариев, проводит каждую задачу через статусы Jira, которые понимает бот, и отправляет ему webhook-уведомления в формате Jira.

> **EN:** This service was developed completely by AI based on the architecture of [helpdeskgram-bot](https://github.com/roaddust2/helpdeskgram-bot).
>
> **RU:** Этот сервис был полностью разработан с помощью ИИ на основе архитектуры [helpdeskgram-bot](https://github.com/roaddust2/helpdeskgram-bot).

## Endpoints | Эндпоинты

**EN:**

| Method | Path | Description |
|---|---|---|
| POST | `/rest/auth/1/session` | Returns a stub `JSESSIONID` session |
| POST | `/rest/api/2/issue` | Stores an issue and starts its status walk |
| POST | `/rest/api/2/issue/{key}/attachments` | Stores attachment metadata and starts the status walk |
| GET | `/rest/api/2/issue/{key}` | Returns the stored issue |
| GET | `/rest/api/2/issue/{key}/comment` | Returns issue comments sorted by creation time |
| GET | `/` | Debug view of all issues in memory |

**RU:**

| Метод | Путь | Описание |
|---|---|---|
| POST | `/rest/auth/1/session` | Возвращает заглушку сессии `JSESSIONID` |
| POST | `/rest/api/2/issue` | Сохраняет задачу и запускает смену ее статусов |
| POST | `/rest/api/2/issue/{key}/attachments` | Сохраняет метаданные вложений и запускает смену статусов |
| GET | `/rest/api/2/issue/{key}` | Возвращает сохраненную задачу |
| GET | `/rest/api/2/issue/{key}/comment` | Возвращает комментарии задачи, отсортированные по времени создания |
| GET | `/` | Отладочный список всех задач в памяти |

## Configuration | Настройка

**EN:** All settings are environment variables, see `example.env` for details.
- `BOT_BASE_URL` — bot address without trailing slash, webhooks are sent to `{BOT_BASE_URL}/jira/{key}`. Without it transitions are only logged
- `HOST` — service host (default `0.0.0.0`)
- `PORT` — service port (default `5000`)
- `ATTACHMENTS_TIMEOUT` — fallback wait in seconds when the bot has no attachments (default `10`)
- `FIRST_STEP_DELAY` — delay before the first status change after attachments upload (default `3`)
- `STEP_DELAY` — delay between status changes (default `4`)
- `RETENTION_SECONDS` — finished issues are removed from memory after this period (default `600`)
- `ISSUE_PREFIX` — issue key prefix (default `DEMO`, keys start from a random number to avoid collisions with a stale bot database)
- `COMMENT_BODY` — last comment text, `{key}`, `{summary}` and `{description}` placeholders are supported
- `STRICT_AUTH` — return `401` for unknown session cookies (default `false`)

**RU:** Все настройки задаются переменными окружения, подробности в `example.env`.
- `BOT_BASE_URL` — адрес бота без завершающего слэша, webhooks отправляются на `{BOT_BASE_URL}/jira/{key}`. Без него смена статусов только пишется в лог
- `HOST` — хост сервиса (по умолчанию `0.0.0.0`)
- `PORT` — порт сервиса (по умолчанию `5000`)
- `ATTACHMENTS_TIMEOUT` — запасное ожидание в секундах, если бот создал задачу без вложений (по умолчанию `10`)
- `FIRST_STEP_DELAY` — задержка перед первым изменением статуса после загрузки вложений (по умолчанию `3`)
- `STEP_DELAY` — задержка между изменениями статусов (по умолчанию `4`)
- `RETENTION_SECONDS` — завершенные задачи удаляются из памяти по истечении этого времени (по умолчанию `600`)
- `ISSUE_PREFIX` — префикс ключа задачи (по умолчанию `DEMO`, нумерация начинается со случайного числа, чтобы не пересекаться со старой базой бота)
- `COMMENT_BODY` — текст последнего комментария, поддерживаются подстановки `{key}`, `{summary}` и `{description}`
- `STRICT_AUTH` — возвращать `401` для неизвестной сессионной cookie (по умолчанию `false`)

## Setup | Установка

**EN:**
1. Clone repo
2. Create `.env` file from `example.env` and set `BOT_BASE_URL` to your bot address
3. ```make install```
4. ```make start```
5. The service is available at `http://127.0.0.1:5000`. Set `JIRA_HOME="http://127.0.0.1:5000"` (without trailing slash) in the bot's `.env`
6. ```make test```, ```make test-coverage``` and ```make lint``` to run tests, coverage report and checks

**RU:**
1. Клонируйте репозиторий
2. Создайте файл `.env` на основе `example.env` и укажите в `BOT_BASE_URL` адрес вашего бота
3. ```make install```
4. ```make start```
5. Сервис доступен по адресу `http://127.0.0.1:5000`. Укажите `JIRA_HOME="http://127.0.0.1:5000"` (без завершающего слэша) в `.env` бота
6. ```make test```, ```make test-coverage``` и ```make lint``` для запуска тестов, отчета покрытия и проверок

## Sources
[Flask Docs](https://flask.palletsprojects.com/)  
[About Jira authentification](https://developer.atlassian.com/server/jira/platform/cookie-based-authentication/)  
[Jira REST API Docs 9.12.9](https://docs.atlassian.com/software/jira/docs/api/REST/9.12.9/)
