import {
  Bell, Boxes, Cloud, Code2, DatabaseBackup, PlugZap, Settings, ShieldCheck,
} from '@lucide/vue'
import type { Component } from 'vue'

export type FieldType = 'text' | 'email' | 'number' | 'boolean' | 'password' | 'select'

export interface SettingsField {
  key: string
  label: string
  type: FieldType
  hint?: string
  options?: Array<{ value: string; label: string }>
}

export interface SettingsSection {
  key: string
  label: string
  description: string
  icon: Component
  fields: SettingsField[]
}

/** Declarative description of the settings UI. Mirrors the Pydantic schemas on
 *  the server; adding a field here never changes the validation rules. */
export const settingsSections: SettingsSection[] = [
  {
    key: 'general', label: 'Общие', description: 'Название, язык и режим обслуживания', icon: Settings,
    fields: [
      { key: 'site_title', label: 'Название платформы', type: 'text' },
      { key: 'admin_email', label: 'Email администратора', type: 'email' },
      { key: 'site_description', label: 'Описание', type: 'text' },
      { key: 'timezone', label: 'Часовой пояс', type: 'text' },
      {
        key: 'language', label: 'Язык интерфейса', type: 'select',
        options: [{ value: 'ru', label: 'Русский' }, { value: 'en', label: 'English' }],
      },
      { key: 'default_subscription_years', label: 'Подписка по умолчанию, лет', type: 'number' },
      { key: 'maintenance_mode', label: 'Режим обслуживания', type: 'boolean', hint: 'Ограничить публичные маршруты на время технических работ' },
    ],
  },
  {
    key: 'security', label: 'Безопасность', description: 'Сессии, 2FA и ограничения входа', icon: ShieldCheck,
    fields: [
      { key: 'password_min_length', label: 'Минимальная длина пароля', type: 'number' },
      { key: 'session_timeout', label: 'Время сессии, минут', type: 'number' },
      { key: 'require_2fa', label: 'Обязательная двухфакторная авторизация', type: 'boolean' },
      { key: 'telegram_2fa_chat_id', label: 'Telegram Chat ID для 2FA', type: 'text' },
      { key: 'max_login_attempts', label: 'Попыток входа', type: 'number' },
      { key: 'lockout_duration', label: 'Блокировка, секунд', type: 'number' },
      { key: 'api_rate_limit', label: 'API-запросов в минуту', type: 'number' },
    ],
  },
  {
    key: 'ar', label: 'AR-контент', description: 'Обработка маркеров и медиа', icon: Boxes,
    fields: [
      { key: 'marker_generation_enabled', label: 'Генерация маркеров', type: 'boolean' },
      { key: 'video_processing_enabled', label: 'Обработка видео', type: 'boolean' },
      { key: 'thumbnail_quality', label: 'Качество preview, %', type: 'number' },
      { key: 'mindar_max_features', label: 'Максимум признаков', type: 'number' },
      { key: 'default_content_lifetime_years', label: 'Срок контента, лет', type: 'number' },
      { key: 'default_ar_viewer_theme', label: 'Тема AR-просмотрщика', type: 'text' },
    ],
  },
  {
    key: 'notifications', label: 'Уведомления', description: 'SMTP, Telegram и правила оповещения', icon: Bell,
    fields: [
      { key: 'email_enabled', label: 'Email-уведомления', type: 'boolean' },
      { key: 'notification_recipient_email', label: 'Получатель', type: 'email' },
      { key: 'smtp_host', label: 'SMTP-сервер', type: 'text' },
      { key: 'smtp_port', label: 'SMTP-порт', type: 'number' },
      { key: 'smtp_username', label: 'SMTP-логин', type: 'text' },
      { key: 'smtp_password', label: 'Новый SMTP-пароль', type: 'password', hint: 'Оставьте пустым, чтобы сохранить текущий пароль' },
      { key: 'smtp_from_email', label: 'Email отправителя', type: 'email' },
      { key: 'telegram_enabled', label: 'Telegram включён', type: 'boolean' },
      { key: 'telegram_bot_token', label: 'Новый токен Telegram-бота', type: 'password', hint: 'Оставьте пустым, чтобы сохранить текущий токен' },
      { key: 'telegram_admin_chat_id', label: 'Telegram Chat ID', type: 'text' },
      { key: 'telegram_alerts_enabled', label: 'Системные алерты в Telegram', type: 'boolean' },
      { key: 'alert_on_critical', label: 'Критические события', type: 'boolean' },
      { key: 'alert_on_warning', label: 'Предупреждения', type: 'boolean' },
      { key: 'alert_on_backup_failed', label: 'Ошибка backup', type: 'boolean' },
      { key: 'alert_on_storage_failed', label: 'Ошибка хранилища', type: 'boolean' },
      { key: 'alert_on_health_degraded', label: 'Ухудшение health status', type: 'boolean' },
    ],
  },
  {
    key: 'storage', label: 'Хранилище', description: 'Лимиты файлов и CDN', icon: Cloud,
    fields: [
      { key: 'default_storage', label: 'Хранилище по умолчанию', type: 'text' },
      { key: 'max_file_size', label: 'Максимальный файл, МБ', type: 'number' },
      { key: 'cdn_enabled', label: 'Использовать CDN', type: 'boolean' },
      { key: 'cdn_url', label: 'CDN URL', type: 'text' },
      { key: 'backup_enabled', label: 'Резервное копирование', type: 'boolean' },
      { key: 'backup_retention_days', label: 'Хранение копий, дней', type: 'number' },
    ],
  },
  {
    key: 'backup', label: 'Backup', description: 'Расписание и GFS-ротация', icon: DatabaseBackup,
    fields: [
      { key: 'backup_enabled', label: 'Автоматические копии', type: 'boolean' },
      { key: 'backup_company_id', label: 'ID компании с Яндекс Диском', type: 'number' },
      { key: 'backup_yd_folder', label: 'Папка на Яндекс Диске', type: 'text' },
      {
        key: 'backup_schedule', label: 'Режим расписания', type: 'select',
        options: [
          { value: 'daily', label: 'Ежедневно' },
          { value: '12h', label: 'Каждые 12 часов' },
          { value: 'weekly', label: 'Еженедельно' },
          { value: 'custom', label: 'Cron' },
        ],
      },
      { key: 'backup_cron', label: 'Cron-выражение', type: 'text' },
      { key: 'backup_keep_daily', label: 'Дневных копий', type: 'number' },
      { key: 'backup_keep_weekly', label: 'Недельных копий', type: 'number' },
      { key: 'backup_keep_monthly', label: 'Месячных копий', type: 'number' },
      { key: 'backup_keep_yearly', label: 'Годовых копий', type: 'number' },
    ],
  },
  {
    key: 'api', label: 'API', description: 'Ключи, webhooks и CORS', icon: Code2,
    fields: [
      { key: 'api_keys_enabled', label: 'API-ключи', type: 'boolean' },
      { key: 'webhook_enabled', label: 'Webhook включён', type: 'boolean' },
      { key: 'webhook_url', label: 'Webhook URL', type: 'text' },
      { key: 'documentation_public', label: 'Публичная документация', type: 'boolean' },
    ],
  },
  {
    key: 'integrations', label: 'Интеграции', description: 'Внешние сервисы платформы', icon: PlugZap,
    fields: [
      { key: 'google_oauth_enabled', label: 'Google OAuth', type: 'boolean' },
      { key: 'google_client_id', label: 'Google Client ID', type: 'text' },
      { key: 'payment_provider', label: 'Платёжный провайдер', type: 'text' },
      { key: 'stripe_public_key', label: 'Публичный ключ Stripe', type: 'text' },
      { key: 'analytics_enabled', label: 'Внешняя аналитика', type: 'boolean' },
      { key: 'analytics_provider', label: 'Провайдер аналитики', type: 'text' },
    ],
  },
]
