import { useCallback, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { apiClient, type AuthUser } from '../api/client';
import { useApiErrorCopy } from '../api/error-copy';
import { useUiPreferences } from '../i18n/context';

interface FirstRunProps {
  mode: 'setup' | 'login';
  onAuthenticated: (user: AuthUser) => void;
}

export function FirstRunPage({ mode, onAuthenticated }: FirstRunProps) {
  const { t } = useUiPreferences();
  const errorCopy = useApiErrorCopy();
  const navigate = useNavigate();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = useCallback(
    async (event: React.FormEvent) => {
      event.preventDefault();
      if (!email.trim() || !password || submitting) return;
      if (mode === 'setup' && password !== confirmPassword) {
        setError(t('passwordMismatch'));
        return;
      }

      setSubmitting(true);
      setError('');
      try {
        const res =
          mode === 'setup'
            ? await apiClient.setupOwner({
                email: email.trim(),
                password,
              })
            : await apiClient.login({
                email: email.trim(),
                password,
              });
        onAuthenticated(res.user);
        navigate('/command-center');
      } catch (err) {
        setError(errorCopy(err, 'errorAuthentication'));
      } finally {
        setSubmitting(false);
      }
    },
    [email, password, confirmPassword, mode, submitting, onAuthenticated, navigate, errorCopy, t],
  );

  return (
    <section data-testid="first-run-page" className="page">
      <h1 data-testid={mode === 'setup' ? 'first-run-heading' : 'login-heading'}>
        {mode === 'setup' ? t('firstRunHeading') : t('loginHeading')}
      </h1>

      <form onSubmit={handleSubmit} className="auth-form card">
        <label htmlFor="auth-email-input">{t('emailLabel')}</label>
        <input
          id="auth-email-input"
          type="email"
          dir="ltr"
          data-testid="email-input"
          value={email}
          disabled={submitting}
          onChange={(e) => setEmail(e.target.value)}
        />

        <label htmlFor="auth-password-input">{t('passwordLabel')}</label>
        <input
          id="auth-password-input"
          type="password"
          dir="ltr"
          data-testid="password-input"
          value={password}
          disabled={submitting}
          onChange={(e) => setPassword(e.target.value)}
        />

        {mode === 'setup' && (
          <>
            <label htmlFor="auth-confirm-input">{t('confirmPasswordLabel')}</label>
            <input
              id="auth-confirm-input"
              type="password"
              dir="ltr"
              data-testid="confirm-password-input"
              value={confirmPassword}
              disabled={submitting}
              onChange={(e) => setConfirmPassword(e.target.value)}
            />
          </>
        )}

        <button
          type="submit"
          data-testid={mode === 'setup' ? 'create-account-button' : 'login-button'}
          disabled={submitting}
        >
          {mode === 'setup' ? t('createAccountButton') : t('signInButton')}
        </button>

        {error && (
          <p data-testid="auth-error" role="alert">
            {error}
          </p>
        )}
      </form>
    </section>
  );
}

export default FirstRunPage;
