import { redirect } from 'next/navigation';

export default function Home() {
  // The Keel console opens on the portfolio overview.
  redirect('/portfolio');
}
