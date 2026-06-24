import { CommonModule } from '@angular/common';
import { Component, OnDestroy, OnInit, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { interval, Subscription } from 'rxjs';
import { ApiService } from './api.service';
import { Bug, Call, Job, Report, Scenario, State, Transcript } from './models';

type Tab = 'overview' | 'calls' | 'bugs' | 'scenarios';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './app.component.html',
  styleUrl: './app.component.scss',
})
export class AppComponent implements OnInit, OnDestroy {
  tab = signal<Tab>('overview');

  state = signal<State | null>(null);
  scenarios = signal<Scenario[]>([]);
  calls = signal<Call[]>([]);
  report = signal<Report | null>(null);
  error = signal<string | null>(null);

  selected = signal<Call | null>(null);
  transcript = signal<Transcript | null>(null);
  transcriptLoading = signal(false);

  severityFilter = signal<string>('all');

  runSelector = 'mvp';
  job = signal<Job | null>(null);
  private jobPoll?: Subscription;

  constructor(private api: ApiService) {}

  ngOnInit(): void {
    this.refresh();
  }

  ngOnDestroy(): void {
    this.jobPoll?.unsubscribe();
  }

  refresh(): void {
    this.api.state().subscribe({
      next: (s) => this.state.set(s),
      error: (e) => this.error.set(this.msg(e)),
    });
    this.api.scenarios().subscribe({ next: (s) => this.scenarios.set(s) });
    this.api.calls().subscribe({ next: (c) => this.calls.set(c) });
    this.api.report().subscribe({ next: (r) => this.report.set(r) });
  }

  setTab(t: Tab): void {
    this.tab.set(t);
  }

  openCall(call: Call): void {
    this.selected.set(call);
    this.transcript.set(null);
    this.transcriptLoading.set(true);
    this.api.transcript(call.tag).subscribe({
      next: (t) => {
        this.transcript.set(t);
        this.transcriptLoading.set(false);
      },
      error: () => {
        this.transcript.set(null);
        this.transcriptLoading.set(false);
      },
    });
  }

  closeCall(): void {
    this.selected.set(null);
    this.transcript.set(null);
  }

  recordingUrl(name: string | null): string | null {
    return name ? this.api.recordingUrl(name) : null;
  }

  filteredBugs(): Bug[] {
    const r = this.report();
    if (!r) return [];
    const f = this.severityFilter();
    return f === 'all' ? r.bugs : r.bugs.filter((b) => b.severity === f);
  }

  bugsForCall(callId: string | null): Bug[] {
    const r = this.report();
    if (!r || !callId) return [];
    return r.bugs.filter((b) => b.call_id === callId);
  }

  runBatch(): void {
    this.api.run(this.runSelector).subscribe({
      next: (res) => this.pollJob(res.job_id),
      error: (e) => this.error.set(this.msg(e)),
    });
  }

  runAnalyze(): void {
    this.api.analyze().subscribe({
      next: (res) => this.pollJob(res.job_id),
      error: (e) => this.error.set(this.msg(e)),
    });
  }

  private pollJob(id: string): void {
    this.error.set(null);
    this.jobPoll?.unsubscribe();
    this.jobPoll = interval(1500).subscribe(() => {
      this.api.job(id).subscribe({
        next: (j) => {
          this.job.set(j);
          if (j.status === 'done' || j.status === 'error') {
            this.jobPoll?.unsubscribe();
            this.refresh();
          }
        },
      });
    });
  }

  dismissJob(): void {
    this.jobPoll?.unsubscribe();
    this.job.set(null);
  }

  duration(sec: number | null): string {
    if (sec == null) return '—';
    const m = Math.floor(sec / 60);
    const s = Math.round(sec % 60);
    return `${m}:${s.toString().padStart(2, '0')}`;
  }

  private msg(e: any): string {
    return e?.error?.detail || e?.message || 'Request failed';
  }
}
