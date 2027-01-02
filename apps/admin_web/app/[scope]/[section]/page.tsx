import { notFound } from "next/navigation";
import Portal from "../../page";
import { sections, platform } from "../../../lib/catalog";
export default async function Route({
  params,
}: {
  params: Promise<{ scope: string; section: string }>;
}) {
  const { scope, section } = await params;
  if (
    !["overview","approvals","gates", ...sections].includes(section) ||
    scope !== (platform(section) ? "platform" : "society")
  )
    notFound();
  return <Portal />;
}
