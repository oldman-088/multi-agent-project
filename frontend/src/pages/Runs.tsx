import { useCallback, useEffect, useState } from 'react';
import { apiClient, type Run, type RunEvent } from '../api/client';
import { useApiErrorCopy } from '../api/error-copy';
import { useUiPreferences } from '../i18n/context';

export function RunsPage() {
  const { t } = useUiPreferences();
  const errorCopy = useApiErrorCopy();
  const [runs, setRuns] = useState<Run[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  /** Run whose event timeline is open; drives the unique id of the timeline list. */
  const timelineTitleId = selectedRunId ? `run-timeline-title-${selectedRunId}` : 'run-timeline-title';
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [liveBrowserRunId, setLiveBrowserRunId] = useState<string | null>(null);
  const [resumedRunId, setResumedRunId] = useState<string | null>(null);
  const [error, setError] = useState('');

  const loadRuns = useCallback(async () => {
    setError('');
    try {
      const data = await apiClient.listRuns();
      setRuns(data);
    } catch (err) {
      setError(errorCopy(err, 'errorLoadRuns'));
    }
  }, [errorCopy]);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  const handleSelectRun = useCallback(async (runId: string) => {
    setSelectedRunId(runId);
    try {
      const items = await apiClient.getRunEvents(runId);
      setEvents(items);
    } catch (err) {
      setError(errorCopy(err, 'errorLoadEvents'));
    }
  }, [errorCopy]);

  const handleResume = useCallback(async (runId: string) => {
    try {
      const updated = await apiClient.resumeRun(runId);
      setRuns((prev) => prev.map((r) => (r.id === runId ? updated : r)));
      setResumedRunId(runId);
      const items = await apiClient.getRunEvents(runId);
      setEvents(items);
    } catch (err) {
      setError(errorCopy(err, 'errorResumeRun'));
    }
  }, [errorCopy]);

  return (
    <section data-testid="runs-page" className="page">
      <h1 data-testid="runs-heading">{t('runsHeading')}</h1>

      {error && (
        <p data-testid="runs-error" role="alert">
          {error}
        </p>
      )}

      {runs.length === 0 ? (
        <p data-testid="runs-empty">{t('noRunsYet')}</p>
      ) : (
        <ul className="stack-list">
          {runs.map((run) => (
            <li key={run.id} data-testid="run-row" data-run-id={run.id} className="row-item">
              <span className="ltr-island" dir="ltr">
                {run.id}
              </span>
              <span className="ltr-island" dir="ltr">
                {run.status}
              </span>
              {/* Opening the timeline is a real button so it is reachable by Tab
                  and Enter/Space (SPEC §8.2 "full keyboard operation"), not a
                  click handler on a non-interactive list item. */}
              <button
                type="button"
                className="btn-secondary"
                data-testid="open-timeline-button"
                aria-expanded={selectedRunId === run.id}
                onClick={() => void handleSelectRun(run.id)}
              >
                {t('viewTimelineButton')}
              </button>
              {run.status === 'waiting_for_user' && (
                <button
                  type="button"
                  data-testid="open-live-browser-button"
                  onClick={(e) => {
                    e.stopPropagation();
                    setLiveBrowserRunId(run.id);
                  }}
                >
                  {t('openLiveBrowser')}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}

      {liveBrowserRunId && (
        <section data-testid="live-browser-panel" className="card">
          <div data-testid="waiting-for-user-banner" className="banner-warning">
            <span>{t('waitingForUserBanner')}</span>
            <button
              type="button"
              data-testid="resume-button"
              onClick={() => void handleResume(liveBrowserRunId)}
            >
              {t('resumeRunButton')}
            </button>
          </div>
          {resumedRunId === liveBrowserRunId && (
            <p data-testid="resumed-indicator" role="status" aria-live="polite">
              {t('resumedIndicator')}
            </p>
          )}
        </section>
      )}

      {selectedRunId && (
        <section className="card" data-testid="timeline-panel">
          {/* The run list above is already a list; this second list carries an
              explicit, run-specific name so the two are distinguishable
              (axe landmark-unique / list naming). */}
          <h2 id={timelineTitleId} className="sr-only">
            {t('runTimelineHeading')}
          </h2>
          <ul
            data-testid="timeline-list"
            className="stack-list"
            aria-labelledby={timelineTitleId}
          >
            {events.map((evt) => (
              <li key={evt.event_id} data-testid="timeline-event" className="row-item">
                <span className="ltr-island" dir="ltr">
                  #{evt.sequence} {evt.event_type}
                </span>
                <span className="ltr-island" dir="ltr">
                  {evt.created_at}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </section>
  );
}

export default RunsPage;
