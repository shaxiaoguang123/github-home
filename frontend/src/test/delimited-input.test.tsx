import { useState } from "react";
import { expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DelimitedInput } from "../components/DelimitedInput";

it("lets users type comma-separated technical tags and accepts an external reset", async () => {
  function Form() {
    const [tags, setTags] = useState<string[]>([]);
    return (
      <>
        <DelimitedInput aria-label="标签" value={tags} onChange={setTags} />
        <output aria-label="已解析标签">{JSON.stringify(tags)}</output>
        <button onClick={() => setTags(["Linux"])}>载入另一份记录</button>
      </>
    );
  }
  const user = userEvent.setup();
  render(<Form />);
  const input = screen.getByRole("textbox", { name: "标签" });

  await user.type(input, "C++, ");
  expect(input).toHaveValue("C++, ");
  expect(screen.getByLabelText("已解析标签")).toHaveTextContent('["C++"]');
  await user.type(input, "RAII");
  expect(input).toHaveValue("C++, RAII");
  expect(screen.getByLabelText("已解析标签")).toHaveTextContent(
    '["C++","RAII"]',
  );

  await user.click(screen.getByRole("button", { name: "载入另一份记录" }));
  expect(input).toHaveValue("Linux");
  await user.type(input, ", epoll");
  expect(input).toHaveValue("Linux, epoll");
  expect(screen.getByLabelText("已解析标签")).toHaveTextContent(
    '["Linux","epoll"]',
  );
});
