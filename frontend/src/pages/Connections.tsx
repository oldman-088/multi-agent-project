import { useCallback, useEffect, useState } from 'react';
import { apiClient, type BrowserDevice } from '../api/client';
import { useApiErrorCopy } from '../api/error-copy';
import { useUiPreferences } from '../i18n/context';

export function ConnectionsPage() {
  const { t } = useUiPreferences();
  const errorCopy = useApiErrorCopy();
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
      setError(errorCopy(err, 'errorLoadDevices'));
    }
  }, [errorCopy]);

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
      setError(errorCopy(err, 'errorStartPairing'));
    } finally {
      setBusy(false);
    }
  }, [errorCopy]);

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
        setError(errorCopy(err, 'errorPairDevice'));
      } finally {
        setBusy(false);
      }
    },
    [codeInput, busy, errorCopy],
  );

  const handleRevoke = useCallback(async (id: string) => {
    try {
      const updated = await apiClient.revokeBrowserDevice(id);
      setDevices((prev) => prev.map((d) => (d.id === id ? updated : d)));
    } catch (err) {
      setError(errorCopy(err, 'errorRevokeDevice'));
    }
  }, [errorCopy]);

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
          <p data-testid="pairing-code-display">
            <span>{t('pairingCodeLabel')}</span>{' '}
            {/* The code itself is addressable on its own: the label is
                localized, so a journey (or a screen reader) must be able to read
                the one-time code without the label text around it. */}
            <span className="ltr-island" dir="ltr" data-testid="pairing-code-value">
              {pairingCode}
            </span>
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
              {/* The translated label stays in the document direction and only
                  the raw protocol token is an LTR island, so `(READY)` cannot be
                  bidi-mirrored inside Arabic or Persian text (SPEC §8.2). */}
              <span data-testid="device-state">
                {dev.state === 'READY' ? (
                  <>
                    {t('deviceConnected')}{' '}
                    <span className="ltr-island" dir="ltr">({dev.state})</span>
                  </>
                ) : (
                  <span className="ltr-island" dir="ltr">{dev.state}</span>
                )}
              </span>
              {!dev.revoked && (
                <button
                  type="button"
                  className="btn-secondary"
                  data-testid="revoke-device-button"
                  aria-label={`${t('revokeDevice')}: ${dev.name}`}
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
