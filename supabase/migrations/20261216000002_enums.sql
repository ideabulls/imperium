-- 0002 enums: closed sets shared across schemas. New values are added with
-- "alter type ... add value", never by rewriting rows.
create type core.user_role as enum ('founder', 'manager', 'employee');
create type core.user_status as enum ('invited', 'active', 'deactivated');
create type core.actor_type as enum ('user', 'imperium', 'system');
create type core.visibility as enum ('everyone', 'staff', 'teams', 'founder_only', 'owner_only');
create type core.source_type as enum ('manual', 'upload', 'note', 'interview', 'mail', 'crm', 'invoicing', 'checkin', 'hub', 'meeting');
create type core.currency as enum ('NGN', 'USD', 'GBP', 'EUR');
create type core.login_result as enum ('success', 'failure', 'locked');
create type core.account_link_kind as enum ('first_sign_in', 'reset');
create type core.account_link_method as enum ('one_time_link', 'temp_password');

create type ai.risk_level as enum ('low', 'medium', 'high');
create type ai.draft_status as enum ('draft', 'approved', 'edited_approved', 'rejected', 'expired');
create type ai.run_result as enum ('success', 'failure', 'refused_phase', 'refused_budget');

create type ops.job_status as enum ('queued', 'running', 'done', 'failed', 'cancelled');
