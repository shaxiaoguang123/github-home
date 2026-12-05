import { Extension, type Editor } from "@tiptap/react";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";

const folds = new PluginKey<Set<number>>("document-folds");
export const Folding = Extension.create({
  name: "headingFolds",
  addProseMirrorPlugins() {
    return [
      new Plugin<Set<number>>({
        key: folds,
        state: {
          init: () => new Set(),
          apply(tr, old) {
            const next = new Set<number>();
            for (const pos of old) {
              const mapped = tr.mapping.mapResult(pos);
              if (
                !mapped.deleted &&
                tr.doc.nodeAt(mapped.pos)?.type.name === "heading"
              )
                next.add(mapped.pos);
            }
            const toggle = tr.getMeta(folds);
            if (toggle === "open") next.clear();
            else if (typeof toggle === "number") {
              if (next.has(toggle)) next.delete(toggle);
              else next.add(toggle);
            }
            return next;
          },
        },
        props: {
          decorations(state) {
            const closed = folds.getState(state);
            if (!closed?.size) return null;
            const hidden: Decoration[] = [];
            let level = 0;
            state.doc.forEach((node, pos) => {
              const heading =
                node.type.name === "heading" ? Number(node.attrs.level) : 0;
              if (heading && heading <= level) level = 0;
              if (level)
                hidden.push(
                  Decoration.node(pos, pos + node.nodeSize, {
                    class: "v3-folded",
                  }),
                );
              else if (heading && closed.has(pos)) level = heading;
            });
            return DecorationSet.create(state.doc, hidden);
          },
        },
      }),
    ];
  },
});
export function Outline({ editor }: { editor: Editor }) {
  const headings: { pos: number; level: number; text: string }[] = [];
  editor.state.doc.forEach((node, pos) => {
    if (node.type.name === "heading")
      headings.push({
        pos,
        level: node.attrs.level,
        text: node.textContent || "未命名标题",
      });
  });
  if (!headings.length) return null;
  return (
    <nav aria-label="文档大纲" className="v3-outline">
      <h3>文档大纲</h3>
      {headings.map(({ pos, level, text }) => {
        const closed = folds.getState(editor.state)?.has(pos);
        return (
          <div key={pos} style={{ paddingLeft: (level - 1) * 8 }}>
            <button
              type="button"
              aria-expanded={!closed}
              aria-label={(closed ? "展开" : "折叠") + text}
              onClick={() => {
                editor.commands.setTextSelection(pos + 1);
                editor.view.dispatch(editor.state.tr.setMeta(folds, pos));
              }}
            >
              {closed ? "▸" : "▾"}
            </button>
            <button
              type="button"
              onClick={() => {
                editor.view.dispatch(editor.state.tr.setMeta(folds, "open"));
                editor
                  .chain()
                  .focus()
                  .setTextSelection(pos + 1)
                  .scrollIntoView()
                  .run();
              }}
            >
              {text}
            </button>
          </div>
        );
      })}
    </nav>
  );
}
