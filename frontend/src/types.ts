export type Profile = {
  login_id: string; name: string; client: string;
  is_employee: boolean; must_change_password: boolean; pending_approvals: number;
};

export type LeaveType = {
  id: number; name: string; half_day_allowed: boolean; requires_document: boolean;
  balances: { year: number; available: number }[]; limit: string | null;
};

export type HistoryLine = { at: string; action: string; by: string; reason: string };

export type Leave = {
  id: number; type: string; type_id: number; start: string; end: string; days: number;
  half_days: string[]; reason: string; status: string; waiting_on: string[]; history: HistoryLine[];
  can_cancel: boolean; can_resubmit: boolean; can_request_cancel: boolean; can_appeal: boolean;
  appeal_deadline: string | null; appeal_waiting: boolean;
  cancellation: { status: string; reason: string; waiting_on: string[]; history: HistoryLine[] } | null;
};

export type Task = {
  id: string; type: string; requester: string; employee_number: string; due_at: string | null;
  title: string; start?: string; end?: string; days?: number; half_days?: string[];
  reason?: string; note?: string;
};
