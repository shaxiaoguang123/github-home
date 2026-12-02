import { lazy, Suspense, type ComponentProps } from "react";
import { Loading } from "../ui";

const Reader = lazy(() =>
  import("./Renderer").then((m) => ({ default: m.Markdown })),
);
const Editor = lazy(() =>
  import("./Editor").then((m) => ({ default: m.MarkdownEditor })),
);

export function Markdown(props: ComponentProps<typeof Reader>) {
  return (
    <Suspense fallback={<Loading />}>
      <Reader {...props} />
    </Suspense>
  );
}

export function MarkdownEditor(props: ComponentProps<typeof Editor>) {
  return (
    <Suspense fallback={<Loading />}>
      <Editor {...props} />
    </Suspense>
  );
}
