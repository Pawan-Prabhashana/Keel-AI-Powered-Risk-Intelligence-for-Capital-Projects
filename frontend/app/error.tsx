'use client';

import { ErrorState, PageContainer } from '@/components/keel';

export default function PageError({ reset }: { error: Error; reset: () => void }) {
  return (
    <PageContainer>
      <ErrorState message="Something on this page broke. Your data is safe." onRetry={reset} />
    </PageContainer>
  );
}
