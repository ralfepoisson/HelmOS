import { Page } from '@playwright/test';

export async function installAdminSession(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const encodeJwtSegment = (value: unknown) =>
      btoa(JSON.stringify(value)).replace(/=/g, '').replace(/\+/g, '-').replace(/\//g, '_');
    const expiresAt = Math.floor(Date.now() / 1000) + 3600;
    const token = `${encodeJwtSegment({ alg: 'none', typ: 'JWT' })}.${encodeJwtSegment({
      userid: 'admin-user-1',
      accountId: 'account-1',
      email: 'ralfepoisson@gmail.com',
      displayName: 'Ralfe Poisson',
      isAdmin: true,
      exp: expiresAt
    })}.signature`;

    window.localStorage.setItem('helmos.auth.token', token);
    window.localStorage.setItem(
      'helmos.auth.session',
      JSON.stringify({
        userId: 'admin-user-1',
        accountId: 'account-1',
        email: 'ralfepoisson@gmail.com',
        displayName: 'Ralfe Poisson',
        avatarUrl: null,
        expiresAt,
        appRole: 'ADMIN'
      })
    );
  });
}
