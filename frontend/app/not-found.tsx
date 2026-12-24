import Link from 'next/link';
import { EmptyState, PageContainer } from '@/components/keel';

export default function NotFound() {
  return (
    <PageContainer>
      <EmptyState
        title="There is nothing here"
        description="The page may have moved, or the shipment may have been delivered."
        action={
          <Link href="/portfolio" className="text-sm text-fg underline underline-offset-4">
            Go to the portfolio
          </Link>
        }
      />
    </PageContainer>
  );
}
