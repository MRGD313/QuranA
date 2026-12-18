# استقرار QuranA

دو حالت اجرا وجود دارد: polling محلی (`app.py`) و webhook برای میزبانی
(`server.py`). برای اجرای محلی فقط بخش اول README کافی است؛ این سند مخصوص
استقرار است.

## متغیرهای محیطی

| متغیر | الزامی | توضیح |
|---|---|---|
| `BALE_TOKEN` | بله | توکن ربات بله؛ فقط در `.env` یا متغیرهای محیطی میزبان |
| `WEBHOOK_SECRET` | توصیه‌شده | بخش مخفی مسیر webhook؛ بدون آن مسیر قابل حدس است |
| `PUBLIC_BASE_URL` | خیر | آدرس عمومی سرویس؛ روی Render از `RENDER_EXTERNAL_URL` خوانده می‌شود |
| `PORT` | خیر | پورت سرور webhook؛ پیش‌فرض ۸۰۸۰ (Render خودش مقدار می‌دهد) |
| `NVIDIA_API_KEY` | خیر | کلید رایگان NVIDIA NIM از `build.nvidia.com` برای فعال‌سازی دستور `/analyze` با DeepSeek |
| `LLM_API_BASE` | خیر | آدرس endpoint سازگار با OpenAI؛ پیش‌فرض `https://integrate.api.nvidia.com/v1` |
| `LLM_MODEL` | خیر | شناسهٔ مدل؛ پیش‌فرض `deepseek-ai/deepseek-v4.1-flash` |
| `LLM_TIMEOUT` | خیر | مهلت انتظار پاسخ مدل به ثانیه؛ پیش‌فرض ۱۲۰ |
| `LLM_MAX_TOKENS` | خیر | سقف توکن خروجی؛ پیش‌فرض ۴۰۹۶ |
| `LLM_MAX_INPUT_CHARS` | خیر | سقف طول متن گزارش برای تحلیل خودکار؛ پیش‌فرض ۱۸۰۰۰۰ |
| `ACTIVITY_LOG_CHAT_ID` | خیر | شناسهٔ عددی کانال (مثل `-100...`) یا `@username` کانال عمومی؛ با تنظیم آن لاگ فعالیت روشن می‌شود |
| `ACTIVITY_LOG_IDENTIFIERS` | خیر | `full` (پیش‌فرض؛ یوزرنیم/نام/شناسه) / `hash` (فقط شناسهٔ هش‌شده) / `none` |
| `ACTIVITY_LOG_HASH_SALT` | خیر | نمک طولانی برای هش کاربران در حالت `hash` |

هرگز توکن را در Issue، PR، اسکرین‌شات یا کد قرار ندهید. `.env` در `.gitignore` است.

## لاگ فعالیت در کانال بله

ربات را در کانال **ادمین** کنید، سپس شناسهٔ کانال را یکی از این دو راه بگیرید:

1. **فوروارد پیام کانال به ربات:** هر پیام کانال را در چت خصوصی ربات فوروارد
   کنید؛ ربات شناسهٔ کانال را پاسخ می‌دهد. (برای کانال خصوصی مطمئن‌ترین راه است.)
2. **اگر کانال نام کاربری عمومی دارد:** همان `@username` را در
   `ACTIVITY_LOG_CHAT_ID` بگذارید.

سپس در Render این متغیرها را تنظیم و سرویس را ری‌استارت کنید:

```text
ACTIVITY_LOG_CHAT_ID=-1001234567890
ACTIVITY_LOG_IDENTIFIERS=full        # پیش‌فرض؛ برای ناشناس‌سازی: hash یا none
ACTIVITY_LOG_HASH_SALT=<یک رشتهٔ تصادفی طولانی>
```

> **نکتهٔ مهم:** تا وقتی `ACTIVITY_LOG_CHAT_ID` در متغیرهای محیطی سرویس
> (Render → Environment) تنظیم نشود، لاگ خاموش است و هیچ پیامی به کانال
> نمی‌رود. پس از تنظیم و ری‌استارت، ربات یک پیام آزمایشی «لاگ فعالیت فعال شد»
> به کانال می‌فرستد؛ وضعیت را می‌توان در `/healthz` دید:
> `activity_log` (تنظیم‌شده)، `activity_ok` (آخرین ارسال موفق) و
> `activity_error` (خطای کوتاه آخر، بدون توکن).
>
> هر رخداد یک پیام در کانال می‌سازد: زمان تهران، چت، واژه، ریشه، تعداد
> واژه/آیه/بخش، مدت پردازش و کاربر (نام/یوزرنیم/شناسه در حالت `full`).
> پیام‌های کانال به‌جز `/id` پردازش نمی‌شوند و فقط رخدادهای **چت خصوصی** ثبت
> می‌شوند.

## حالت webhook (Render رایگان)

به‌جای اجرای ۲۴/۷، ربات با هر پیام بیدار می‌شود:

```text
بله ──POST──▶ https://<app>.onrender.com/hook/<secret> ──▶ server.py ──▶ پاسخ
```

- سرویس رایگان Render بعد از ۱۵ دقیقه بی‌ترافیک می‌خوابد و با اولین درخواست
  بیدار می‌شود؛ در این معماری همان پیام کاربر درخواست بیدارکننده است.
- اولین پاسخ بعد از یک دورهٔ سکوت حدود ۳۰ تا ۶۰ ثانیه (گاهی بیشتر) طول می‌کشد.
  این موضوع در پیام `/start` به کاربر اطلاع داده می‌شود.
- بله پیام‌ها را تا ۲۴ ساعت نگه می‌دارد؛ اگر سرویس خواب باشد پیام از دست نمی‌رود.
- هر `update_id` فقط یک‌بار پردازش می‌شود، پس تلاش مجدد بله پاسخ تکراری نمی‌سازد.
- اگر جلسهٔ انتخاب ریشه با خوابیدن سرویس از بین برود، کاربر پیام راهنمای
  «جلسه منقضی شده» می‌گیرد و باید واژه را دوباره بفرستد.

### با Blueprint

1. مخزن را در Render به‌صورت Blueprint وصل کنید (`render.yaml`).
2. مقدار `BALE_TOKEN` را در پنل وارد کنید؛ `WEBHOOK_SECRET` خودکار ساخته می‌شود.
3. پس از دیپلوی، `https://<app>.onrender.com/healthz` باید `{"ok": true, ...}` بدهد.
4. آدرس webhook هنگام بالا آمدن خودکار ثبت می‌شود (از `RENDER_EXTERNAL_URL`).

### دستی

```bash
python scripts/set_webhook.py --info
python scripts/set_webhook.py --url https://your-app.onrender.com
python scripts/set_webhook.py --delete   # بازگشت به polling
```

`python app.py` برای اجرای محلی است. اگر webhook فعال باشد، هشدار می‌دهد و
متوقف می‌شود تا اشتباهی سرویس production را از کار نیندازد؛ در آن حالت
`python app.py --force` یا `python scripts/set_webhook.py --delete` بزنید.

## دیتابیس در استقرار

`data/quran.db` در گیت نیست؛ `render.yaml` آن را در مرحلهٔ build با
`scripts/download_data.py` و `scripts/prepare_data.py` می‌سازد. اگر build به
شبکه دسترسی نداشت، دیتابیس را با `git add -f data/quran.db` کامیت کنید
(به یاد داشته باشید که داده‌های صرفی GPL هستند؛ `THIRD_PARTY_NOTICES.md`).

## حالت polling محلی

```bash
python app.py
```

حلقهٔ `getUpdates` هر ۳۰ ثانیه اجرا می‌شود. برای توقف `Ctrl+C`. اگر ربات روی
webhook تنظیم شده باشد، ابتدا با `scripts/set_webhook.py --delete` آن را بردارید.

## عیب‌یابی دیپلوی خودکار

اگر با وجود `Auto-Deploy = On Commit`، commit جدید در تب **Events** رندر دیده
نمی‌شود:

1. در **Settings → Build → Source** مخزن و برنچ `main` را دوباره تأیید کنید و
   **Git Credentials → Use My Credentials** را بزنید.
2. در GitHub، بخش **Settings → Applications → Installed GitHub Apps** مطمئن
   شوید اپ Render نصب است و مخزن QuranA در دسترسی آن قرار دارد.
3. یک‌بار **Manual Deploy → Deploy latest commit** بزنید تا سرویس همگام شود.
4. اگر همچنان خودکار نشد، از **Deploy Hook** رندر به‌همراه GitHub Actions
   استفاده کنید (Secret با نام `RENDER_DEPLOY_HOOK`) و Auto-Deploy رندر را
   خاموش کنید تا دیپلوی دوتایی رخ ندهد.

پس از هر دیپلوی، نسخهٔ زنده را از `/healthz` بررسی کنید؛ مقدار `version` باید با
`APP_VERSION` در `config.py` یکی باشد.
