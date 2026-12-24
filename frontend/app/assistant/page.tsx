import { AssistantView } from './view';

export const metadata = { title: 'Assistant' };

export default async function Page({ searchParams }: { searchParams: Promise<{ q?: string }> }) {
  const { q } = await searchParams;
  // A new question from the search box starts a fresh conversation.
  return <AssistantView key={q ?? ''} initialQuestion={q ?? null} />;
}
