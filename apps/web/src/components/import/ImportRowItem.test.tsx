import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { ImportRowItem } from "./ImportRowItem";
import type { ImportRow } from "../../lib/import-workspace";

afterEach(cleanup);
const row: ImportRow = {
  id: "row",
  name: "synthetic.mp4",
  size: 100,
  lastModified: 1,
  episodeNo: 1,
  title: "合成测试",
  state: "failed",
  bytes: 20,
  error: "连接失败",
  origin: "new",
};
function props() {
  return {
    row,
    index: 0,
    total: 2,
    dragging: false,
    frozen: false,
    generationLocked: false,
    canUpload: true,
    busy: false,
    problem: "",
    onDragStart: vi.fn(),
    onDragMove: vi.fn(),
    onDragEnd: vi.fn(),
    onDragKey: vi.fn(),
    onMove: vi.fn(),
    onTitle: vi.fn(),
    onRetryUpload: vi.fn(),
    onRetryPrepare: vi.fn(),
    onRemove: vi.fn(),
  };
}
it("keeps retry, title and reorder actions bound to the displayed row", () => {
  const actions = props();
  render(<ImportRowItem {...actions} />);
  fireEvent.click(screen.getByRole("button", { name: "重试上传" }));
  fireEvent.click(screen.getByRole("button", { name: "第 1 集下移" }));
  fireEvent.change(screen.getByLabelText("synthetic.mp4 的标题"), {
    target: { value: "新标题" },
  });
  expect(actions.onRetryUpload).toHaveBeenCalledOnce();
  expect(actions.onMove).toHaveBeenCalledWith(1);
  expect(actions.onTitle).toHaveBeenCalledWith("新标题");
});
it("freezes sorting and title while generation owns the manifest", () => {
  render(<ImportRowItem {...props()} generationLocked />);
  expect(
    (screen.getByLabelText("拖动第 1 集排序") as HTMLButtonElement).disabled,
  ).toBe(true);
  expect(
    (screen.getByLabelText("synthetic.mp4 的标题") as HTMLInputElement)
      .disabled,
  ).toBe(true);
});
