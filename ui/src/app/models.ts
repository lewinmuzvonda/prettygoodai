export interface State {
  model: string;
  voice: string;
  judge_model: string;
  caller_number: string;
  assessment_number: string;
  public_ws_url: string;
  bridge_reachable: boolean;
  counts: { calls: number; recordings_mp3: number; transcripts: number };
}

export interface Scenario {
  id: string;
  family: string;
  persona: string;
  objective: string;
}

export interface Call {
  tag: string;
  scenario_id: string;
  call_id: string | null;
  status: string;
  created_at: string;
  duration_seconds: number | null;
  agent_turns: number | null;
  patient_turns: number | null;
  ended_reason: string | null;
  mp3: string | null;
  ogg: string | null;
}

export interface Turn {
  t: string;
  speaker: 'agent' | 'patient' | string;
  text: string;
}

export interface Transcript {
  tag: string;
  source: string;
  turns: Turn[];
}

export type Severity = 'High' | 'Medium' | 'Low';

export interface Bug {
  title: string;
  severity: Severity;
  anchor: string;
  excerpt: string;
  what_happened: string;
  why_it_matters: string;
  expected_behaviour: string;
  category: string;
  needs_human_review: boolean;
  call_id: string;
}

export interface Report {
  markdown: string;
  bugs: Bug[];
  summary: { High: number; Medium: number; Low: number; total: number };
}

export interface Job {
  id: string;
  kind: string;
  status: 'queued' | 'running' | 'done' | 'error';
  log: string[];
  results: any[];
}
