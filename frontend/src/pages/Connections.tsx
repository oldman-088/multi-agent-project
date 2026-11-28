import { useCallback, useEffect, useState } from 'react';
import { apiClient, ApiError, type BrowserDevice } from '../api/client';
import { useUiPreferences } from '../i18n/context';

export function ConnectionsPage() {
  const { t } = useUiPreferences();
  const [devices, setDevices] = useState<BrowserDevice[]>([]);
  const [pairingCode, setPairingCode] = useState<string>('');
  const [codeInput, setCodeInput] = useState<string>('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const loadDevices = useCallback(async () => {
    setError('');
    try {
      const list = await apiClient.listBrowserDevices();
      setDevices(list);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load devices');
    }
  }, []);

  useEffect(() => {
    void loadDevices();
  }, [loadDevices]);

  const handleStartPairing = useCallback(async () => {
    setBusy(true);
    setError('');
    try {
      const res = await apiClient.startBrowserPairing();
      setPairingCode(res.code);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to start pairing');
    } finally {
      setBusy(false);
    }
  }, []);

  const handleCompletePairing = useCallback(
    async (event: React.FormEvent) => {
      event.preventDefault();
      if (!codeInput.trim() || busy) return;
      setBusy(true);
      setError('');
      try {
        const paired = await apiClient.completeBrowserPairing({
          code: codeInput.trim(),
          terms_acknowledged: true,
        });
        setDevices((prev) => [...prev, paired]);
        setCodeInput('');
        setPairingCode('');
      } catch (err) {
        setError(err instanceof ApiError ? err.message : 'Failed to pair device');
      } finally {
        setBusy(false);
      }
    },
    [codeInput, busy],
  );

  const handleRevoke = useCallback(async (id: string) => {
    try {
      const updated = await apiClient.revokeBrowserDevice(id);
      setDevices((prev) => prev.map((d) => (d.id === id ? updated : d)));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to revoke device');
    }
  }, []);

  return (
    <section data-testid="connections-page" className="page">
      <h1 data-testid="connections-heading">{t('connectionsHeading')}</h1>

      <div className="card">
        <div>
          <button
            type="button"
            data-testid="start-pairing-button"
            disabled={busy}
            onClick={() => void handleStartPairing()}
          >
            {t('startPairingButton')}
          </button>
        </div>

        {pairingCode && (
          <p data-testid="pairing-code-display" className="ltr-island" dir="ltr">
            {pairingCode}
          </p>
        )}

        <form onSubmit={handleCompletePairing} className="pairing-form">
          <label htmlFor="pairing-code-input" className="sr-only">
            {t('pairingCodePlaceholder')}
          </label>
          <input
            id="pairing-code-input"
            dir="ltr"
            data-testid="pairing-code-input"
            value={codeInput}
            placeholder={t('pairingCodePlaceholder')}
            onChange={(e) => setCodeInput(e.target.value)}
          />
          <button type="submit" data-testid="save-connection-button" disabled={busy}>
            {t('saveConnectionButton')}
          </button>
        </form>

        {error && (
          <p data-testid="connections-error" role="alert">
            {error}
          </p>
        )}
      </div>

      <div data-testid="devices-list" className="stack-list">
        {devices.length === 0 ? (
          <p data-testid="devices-empty">{t('noDevicesYet')}</p>
        ) : (
          devices.map((dev) => (
            <div key={dev.id} data-testid="device-row" className="row-item">
              <span>{dev.name}</span>
              <span className="ltr-island" dir="ltr">
                {dev.state === 'READY' ? t('deviceConnected') : dev.state}
              </span>
              {!dev.revoked && (
                <button
                  type="button"
                  className="btn-secondary"
                  data-testid="revoke-device-button"
                  onClick={() => void handleRevoke(dev.id)}
                >
                  {t('revokeDevice')}
                </button>
              )}
            </div>
          ))
        )}
      </div>
    </section>
  );
}

export default ConnectionsPage;
