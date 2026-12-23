# README fix PR

Подготовлена документационная ветка `lab7-delivery-readme-fix` в отдельном
клоне рецензируемого репозитория. Base: `lab6-delivery`.
Commit ветки: `7f06254` и diff содержит только `README.md`.

Изменения покрывают:

- проверку Compose config;
- BuildKit snapshot error и legacy fallback;
- проверку контейнеров и БД;
- ручное применение `004_model_usage.sql`;
- полный набор переменных для `.env.dev`;
- проверку health и generate внутри API container;
- локальный/production Nginx proxy limitation.

Прямой push попытался выполнить и получил GitHub `403: Permission denied`.
Fork через `gh repo fork` также получил `403: Resource not accessible by
integration`.

Настоящая ссылка на PR не создана и намеренно не выдумана.

После создания fork фактическая повторная проверка 2026-12-23 дала:

- fork доступен и учётная запись fork owner имеет permission `ADMIN`;
- HTTPS push ветки в fork получил `403: Permission denied`;
- `gh auth setup-git` не изменил результат;
- GitHub API создания ветки получил
  `403: Resource not accessible by integration`;
- SSH-авторизация GitHub получила `Permission denied (publickey)`;
- ветка `lab7-delivery-readme-fix` в fork отсутствует;
- PR в исходный репозиторий не создан.

Из-за отсутствия write authorization ветку нельзя опубликовать только этими
credentials. README patch остаётся локальным commit в отдельном clone.

## Что сделать вручную

1. Создать fork репозитория в аккаунте пользователя.
2. В локальном clone добавить fork remote:

```bash
cd /tmp/nedelnyy-daydzhest-review
git remote add fork <HTTPS_OR_SSH_FORK_URL>
git push fork lab7-delivery-readme-fix
```

3. Открыть PR:

- base: `lab6-delivery`;
- head: `<fork-owner>:lab7-delivery-readme-fix`;
- title: `Lab7: Fix deployment instructions after Delivery review`;
- описание: кратко указать проверенный SHA
  `2808a8ee0b564026d6f953b3f89d83dcb6431278`, реальную проблему с 004 migration,
  Nginx production proxy, `.env.dev`, unpinned dependencies и exact output.

После создания заменить этот раздел настоящей ссылкой PR.
