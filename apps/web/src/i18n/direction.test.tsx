import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../../../../frontend/src/App';
import {
  DEFAULT_LOCALE,
  LOCALE_DIRECTION,
  LOCALE_STORAGE_KEY,
  applyDocumentLanguage,
  documentLanguageAttributes,
  isSupportedLocale,
  resolveActiveLocale,
  resolveDirection,
} from './direction';

beforeEach(() => {
  localStorage.clear();
  document.documentElement.removeAttribute('lang');
  document.documentElement.removeAttribute('dir');
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => ({
      ok: true,
      status: 200,
      text: async () => {
        if (url === '/api/auth/status') return JSON.stringify({ initialized: true });
        if (url === '/api/auth/me') {
          return JSON.stringify({
            id: 'u1',
            email: 'owner@example.com',
            role: 'owner',
            organization_id: 'org1',
          });
        }
        if (url === '/api/system/emergency-stop') {
          return JSON.stringify({ engaged: false, reason: null });
        }
        return JSON.stringify([]);
      },
    })),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  document.documentElement.removeAttribute('lang');
  document.documentElement.removeAttribute('dir');
});

describe('<html dir> and <html lang> derivation from the active language', () => {
  it('maps ar -> rtl, en -> ltr, and fa -> rtl', () => {
    expect(DEFAULT_LOCALE).toBe('ar');
    expect(LOCALE_DIRECTION).toEqual({ ar: 'rtl', en: 'ltr', fa: 'rtl' });
    expect(resolveDirection('ar')).toBe('rtl');
    expect(resolveDirection('en')).toBe('ltr');
    expect(resolveDirection('fa')).toBe('rtl');

    expect(documentLanguageAttributes('ar')).toEqual({ lang: 'ar', dir: 'rtl' });
    expect(documentLanguageAttributes('en')).toEqual({ lang: 'en', dir: 'ltr' });
    expect(documentLanguageAttributes('fa')).toEqual({ lang: 'fa', dir: 'rtl' });
  });

  it('validates supported locale codes and resolves stored preferences safely', () => {
    expect(isSupportedLocale('ar')).toBe(true);
    expect(isSupportedLocale('en')).toBe(true);
    expect(isSupportedLocale('fa')).toBe(true);
    expect(isSupportedLocale('fr')).toBe(false);
    expect(isSupportedLocale(null)).toBe(false);

    expect(resolveActiveLocale(null)).toBe('ar');
    localStorage.setItem(LOCALE_STORAGE_KEY, 'fa');
    expect(resolveActiveLocale(localStorage)).toBe('fa');

    localStorage.setItem(LOCALE_STORAGE_KEY, 'unsupported');
    expect(resolveActiveLocale(localStorage)).toBe('ar');

    const throwingStorage = {
      getItem(): string | null {
        throw new Error('storage blocked');
      },
    };
    expect(resolveActiveLocale(throwingStorage, 'en')).toBe('en');
  });

  it('applyDocumentLanguage sets lang and dir on document.documentElement', () => {
    applyDocumentLanguage('ar', document);
    expect(document.documentElement.getAttribute('lang')).toBe('ar');
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');

    applyDocumentLanguage('en', document);
    expect(document.documentElement.getAttribute('lang')).toBe('en');
    expect(document.documentElement.getAttribute('dir')).toBe('ltr');

    applyDocumentLanguage('fa', document);
    expect(document.documentElement.getAttribute('lang')).toBe('fa');
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');
  });

  it('synchronizes <html lang> and <html dir> when switching languages in the live App shell', async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={['/command-center']}>
        <App />
      </MemoryRouter>,
    );

    expect(await screen.findByTestId('command-center-heading')).toBeInTheDocument();
    expect(document.documentElement.getAttribute('lang')).toBe('ar');
    expect(document.documentElement.getAttribute('dir')).toBe('rtl');

    await user.click(screen.getByTestId('language-switch'));
    await user.click(screen.getByTestId('lang-en'));
    await waitFor(() => {
      expect(document.documentElement.getAttribute('lang')).toBe('en');
      expect(document.documentElement.getAttribute('dir')).toBe('ltr');
    });
    expect(localStorage.getItem(LOCALE_STORAGE_KEY)).toBe('en');

    await user.click(screen.getByTestId('language-switch'));
    await user.click(screen.getByTestId('lang-fa'));
    await waitFor(() => {
      expect(document.documentElement.getAttribute('lang')).toBe('fa');
      expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    });
    expect(localStorage.getItem(LOCALE_STORAGE_KEY)).toBe('fa');

    await user.click(screen.getByTestId('language-switch'));
    await user.click(screen.getByTestId('lang-ar'));
    await waitFor(() => {
      expect(document.documentElement.getAttribute('lang')).toBe('ar');
      expect(document.documentElement.getAttribute('dir')).toBe('rtl');
    });
    expect(localStorage.getItem(LOCALE_STORAGE_KEY)).toBe('ar');
  });
});
