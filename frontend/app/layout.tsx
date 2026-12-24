import type { Metadata } from 'next';
import { KeelShell } from '@/components/keel';
import './globals.css';

export const metadata: Metadata = {
  title: { default: 'Keel', template: '%s | Keel' },
  description: 'Delivery risk intelligence for capital projects.',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">
        <KeelShell>{children}</KeelShell>
      </body>
    </html>
  );
}
