import { useEffect, useRef, useState, type InputHTMLAttributes } from "react";

type InputProps = Omit<
  InputHTMLAttributes<HTMLInputElement>,
  "value" | "defaultValue" | "onChange" | "type"
>;

type DelimitedInputProps = InputProps &
  (
    | { value: string[]; onChange: (value: string[]) => void; numeric?: false }
    | { value: number[]; onChange: (value: number[]) => void; numeric: true }
  );

/** Keep unfinished separators in the editor while the parent stores parsed values. */
export function DelimitedInput(props: DelimitedInputProps) {
  const {
    value,
    onChange: _onChange,
    numeric: _numeric,
    ...inputProps
  } = props;
  const canonical = value.join(", ");
  const valueKey = JSON.stringify(value);
  const lastEmitted = useRef(valueKey);
  const [text, setText] = useState(canonical);

  useEffect(() => {
    // A parent echo of our change must not remove a just-typed comma or space.
    // A different value means an external load/reset and replaces the editor.
    if (valueKey !== lastEmitted.current) {
      lastEmitted.current = valueKey;
      setText(canonical);
    }
  }, [valueKey, canonical]);

  return (
    <input
      {...inputProps}
      type="text"
      value={text}
      onChange={(event) => {
        const raw = event.target.value;
        setText(raw);
        const parts = raw
          .split(/[,，]/)
          .map((item) => item.trim())
          .filter(Boolean);
        if (props.numeric) {
          const parsed = parts
            .map(Number)
            .filter((id) => Number.isSafeInteger(id) && id > 0);
          lastEmitted.current = JSON.stringify(parsed);
          props.onChange(parsed);
        } else {
          lastEmitted.current = JSON.stringify(parts);
          props.onChange(parts);
        }
      }}
    />
  );
}
