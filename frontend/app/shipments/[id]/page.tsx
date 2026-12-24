import type { Metadata } from 'next';
import { ShipmentView } from './view';

type Props = { params: Promise<{ id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  return { title: (await params).id };
}

export default async function Page({ params }: Props) {
  return <ShipmentView id={(await params).id} />;
}
