export interface User {
  id: number
  email: string
  full_name: string
  role: string
  company_id: number | null
  is_super_admin: boolean
}

export interface Bootstrap {
  user: User
  site: { title: string; locale: string; timezone: string }
  permissions: string[]
  flags: Record<string, boolean>
  available_modules: string[]
}

export interface Paginated<T> {
  items: T[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export interface Company {
  id: string
  name: string
  contact_email: string | null
  storage_provider: string
  status: string
  projects_count: number
  ar_content_count?: number
  yandex_connected?: boolean
  created_at: string
}

export interface Project {
  id: string | number
  name: string
  company_id: string | number
  company_name?: string
  status: string
  ar_content_count: number
  created_at: string
}

export interface EmbeddedVideo {
  id: number
  ar_content_id: number
  filename: string
  duration: number | null
  size: number | null
  status: string
  is_active: boolean
  created_at: string
}

export interface PlaybackPayload {
  mode: 'manual' | 'sequential' | 'cyclic'
  activeVideoId: number | null
  videoIds: number[]
}

export interface ARContent {
  id: number
  order_number: string
  unique_id?: string | null
  project_id: number
  company_id: number
  active_video_id?: number | null
  company_name?: string | null
  project_name?: string | null
  customer_name: string | null
  customer_phone: string | null
  customer_email: string | null
  duration_years: number
  views_count: number
  status: string
  marker_status?: string | null
  videos_count?: number
  active_video_title?: string | null
  subscription_end?: string | null
  rotation_next_change?: string | null
  marker_url?: string | null
  marker_metadata?: Record<string, unknown> | null
  public_link?: string | null
  public_url?: string | null
  unique_link?: string | null
  qr_code_url: string | null
  photo_url: string | null
  thumbnail_url: string | null
  video_url: string | null
  videos?: EmbeddedVideo[]
  active_video?: EmbeddedVideo | null
  created_at: string
  updated_at: string
}

export interface PlaybackSimulation {
  at: string
  local_date: string
  timezone: string
  content_id: number
  video_id: number | null
  filename: string | null
  source: string | null
  schedule_id: number | null
  expires_in: number | null
  explanations: string[]
  mutated: boolean
}

export interface CalendarEvent {
  date: string
  content_id: number
  order_number: string
  project_id: number
  company_id: number
  video_id: number | null
  filename: string | null
  source: string | null
  warnings: string[]
}

export interface VideoLibraryItem {
  id: number
  ar_content_id: number
  order_number: string | null
  customer_name: string | null
  company_id: number | null
  filename: string
  preview_url: string | null
  video_url: string | null
  duration: number | null
  width: number | null
  height: number | null
  size_bytes: number | null
  mime_type: string | null
  status: string
  is_active: boolean
  rotation_type: string
  subscription_end: string | null
  schedules_count: number
  rotation_count: number
  in_use: boolean
}

export interface VideoItem {
  id: number
  title: string | null
  video_url: string | null
  preview_url: string | null
  is_active: boolean
  rotation_type: string
  subscription_end: string | null
  status: string
  days_remaining: number | null
  schedules_count: number
  schedules_summary: Array<{
    id: number
    start_time: string
    end_time: string
    status: string
    description: string | null
  }>
}

export interface VideoSchedule {
  id: number
  video_id: number
  start_time: string
  end_time: string
  status: string
  description: string | null
}

export interface RotationDateRule {
  date: string
  video_id: number
  recurring?: boolean
}

export interface RotationSchedule {
  id: number
  rotation_type: string
  default_video_id: number | null
  date_rules: RotationDateRule[]
  video_sequence: number[]
  current_index: number
  random_seed: string | null
  no_repeat_days: number
  cron_expression: string | null
  time_of_day: string | null
  day_of_week: number | null
  day_of_month: number | null
  is_active: boolean
  next_change_at: string | null
  last_changed_at: string | null
  notify_before_expiry_days: number
}

export interface RotationResponse {
  content_id: number
  schedule: RotationSchedule | null
}

export interface MarkerValidation {
  ar_content_id: number
  order_number: string
  marker_url: string | null
  marker_path: string | null
  validation: {
    is_valid: boolean
    width: number | null
    height: number | null
    image_size: number | null
    quality_assessment: string
    warnings: string[]
  }
  metadata: Record<string, unknown>
  recommendations: string[]
  status: string
}

export interface ContentAnalytics {
  ar_content_id: number
  views_30_days: number
}

export interface AnalyticsData {
  days: number
  generated_at: string
  summary: {
    views: number
    unique_sessions: number
    avg_duration: number
    video_rate: number
  }
  daily: TrendPoint[]
  devices: Array<{ name: string; value: number }>
  browsers: Array<{ name: string; value: number }>
  device_models: Array<{ name: string; value: number }>
  companies: Array<{
    id: number
    name: string
    views: number
    sessions: number
    avg_duration: number
    video_rate: number
  }>
  top_content: Array<{
    id: number
    order_number: string
    thumbnail_url: string | null
    photo_url: string | null
    company_id: number
    company_name: string | null
    views: number
  }>
}

export interface TrendPoint {
  day: string
  views: number
}

export interface BackupHealth {
  id: number
  status: string
  started_at: string | null
  finished_at: string | null
  size_bytes: number | null
  backup_type: string
  verification_status: string | null
  restore_test_status: string | null
  age_hours: number | null
}

export interface DashboardData {
  generated_at: string
  companies: { total: number; active: number }
  projects: { total: number; active: number }
  content: { total: number; ready: number; failed: number; low_quality: number }
  views: {
    total: number
    last_30_days: number
    last_7_days: number
    unique_sessions_30d: number
    trend: TrendPoint[]
  }
  backup: BackupHealth | null
  recent_content: Array<ARContent & { company_name: string; project_name: string; marker_status: string | null }>
}

export interface NotificationItem {
  id: number
  title: string
  message: string
  type: string
  is_read: boolean
  created_at: string
}

export interface BackupRecord {
  id: number
  started_at: string | null
  finished_at: string | null
  status: string
  backup_type: string
  size_bytes: number | null
  yd_path: string | null
  company_id: number | null
  error_message: string | null
  trigger: string | null
}

export interface Option {
  id: number
  name: string
  label: string
  status?: string
  company_id?: number
}

export interface OptionsResponse {
  items: Option[]
}

export interface SearchResults {
  query: string
  companies: Array<{ id: number; name: string; status: string }>
  projects: Array<{ id: number; name: string; company_id: number }>
  content: Array<{
    id: number
    order_number: string
    customer_name: string | null
    customer_phone: string | null
    customer_email: string | null
    status: string
    marker_status: string | null
    thumbnail_url: string | null
    photo_url: string | null
  }>
}

export interface StorageConnection {
  id: number
  name: string
  provider: string
  is_active: boolean
  is_default: boolean
  base_path: string
  test_status: string | null
  last_tested_at: string | null
  created_at: string | null
}

export interface LogItem {
  level: string
  text: string
  raw_text: string
}

export interface LogResponse {
  items: LogItem[]
  summary: Record<string, number>
  source: string
  source_label: string
  error: string | null
  count: number
}

export type SettingsData = Record<string, Record<string, unknown>>
