import { HttpClient } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { Observable } from 'rxjs';
import { Call, Job, Report, Scenario, State, Transcript } from './models';

const BASE = '/api';

@Injectable({ providedIn: 'root' })
export class ApiService {
  constructor(private http: HttpClient) {}

  state(): Observable<State> {
    return this.http.get<State>(`${BASE}/state`);
  }

  scenarios(): Observable<Scenario[]> {
    return this.http.get<Scenario[]>(`${BASE}/scenarios`);
  }

  calls(): Observable<Call[]> {
    return this.http.get<Call[]>(`${BASE}/calls`);
  }

  transcript(tag: string): Observable<Transcript> {
    return this.http.get<Transcript>(`${BASE}/calls/${encodeURIComponent(tag)}/transcript`);
  }

  report(): Observable<Report> {
    return this.http.get<Report>(`${BASE}/report`);
  }

  recordingUrl(name: string): string {
    return `${BASE}/recordings/${encodeURIComponent(name)}`;
  }

  run(scenarios: string): Observable<{ job_id: string; scenarios: string[] }> {
    return this.http.post<{ job_id: string; scenarios: string[] }>(`${BASE}/run`, { scenarios });
  }

  analyze(): Observable<{ job_id: string }> {
    return this.http.post<{ job_id: string }>(`${BASE}/analyze`, {});
  }

  job(id: string): Observable<Job> {
    return this.http.get<Job>(`${BASE}/jobs/${id}`);
  }
}
