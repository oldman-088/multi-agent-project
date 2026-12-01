import { useCallback, useEffect, useState } from 'react';
import { apiClient, type Approval } from '../api/client';
import { useApiErrorCopy } from '../api/error-copy';
import { useUiPreferences } from '../i18n/context';

export function ApprovalsPage() {
  const { t } = useUiPreferences();
  const errorCopy = useApiErrorCopy();
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [toast, setToast] = useState('');
  const [error, setError] = useState('');

  const loadApprovals = useCallback(async () => {
    setError('');
    try {
      const data = await apiClient.listApprovals();
      setApprovals(data);
    } catch (err) {
      setError(errorCopy(err, 'errorLoadApprovals'));
    }
  }, [errorCopy]);

  useEffect(() => {
    void loadApprovals();
  }, [loadApprovals]);

  const handleDecision = useCallback(
    async (id: string, decision: 'approved' | 'rejected') => {
      setError('');
      try {
        const updated = await apiClient.decideApproval(id, { decision });
        setApprovals((prev) => prev.map((a) => (a.id === id ? updated : a)));
        setToast(t('approvalToast'));
      } catch (err) {
        setError(errorCopy(err, 'errorSaveApproval'));
      }
    },
    [t, errorCopy],
  );

  return (
    <section data-testid="approvals-page" className="page">
      <h1 data-testid="approvals-heading">{t('approvalsHeading')}</h1>

      {toast && (
        <div data-testid="approval-toast" role="status" aria-live="polite" className="card">
          {toast}
        </div>
      )}

      {error && (
        <p data-testid="approvals-error" role="alert">
          {error}
        </p>
      )}

      {approvals.length === 0 ? (
        <p data-testid="approvals-empty">{t('noApprovalsYet')}</p>
      ) : (
        <ul className="stack-list">
          {approvals.map((item) => (
            <li
              key={item.id}
              data-testid="approval-row"
              data-approval-id={item.id}
              className="row-item"
            >
              <span className="ltr-island" dir="ltr">
                {item.tool_name} ({item.status})
              </span>
              {item.status === 'pending' && (
                <div className="header-controls">
                  <button
                    type="button"
                    data-testid="approve-approval-button"
                    onClick={() => void handleDecision(item.id, 'approved')}
                  >
                    {t('approveActionButton')}
                  </button>
                  <button
                    type="button"
                    className="btn-secondary"
                    data-testid="reject-approval-button"
                    onClick={() => void handleDecision(item.id, 'rejected')}
                  >
                    {t('rejectActionButton')}
                  </button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export default ApprovalsPage;
