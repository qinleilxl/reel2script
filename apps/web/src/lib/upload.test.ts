// Browser/transport protocol fixtures only; these never synthesize recognition results.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { uploadVideo } from "./upload";
import { api, ApiError } from "./api/client";
vi.mock("./api/client", async (original) => ({
  ...(await original<object>()),
  api: vi.fn(),
}));
const call = vi.mocked(api);
const file = new File(["fixture"], "episode.MOV", { lastModified: 42 });
const key = `upload:ep:${file.name}:${file.size}:${file.lastModified}`;
const plan = {
  upload_id: "upload-1",
  strategy: "put",
  url: "https://storage.invalid/private-test",
  parts: [],
  part_size: null,
};
const result = {
  job_id: "job-1",
  media_asset_id: "asset-1",
  state: "validating",
};
beforeEach(() => {
  localStorage.clear();
  call.mockReset();
});
afterEach(() => {
  vi.unstubAllGlobals();
});

it("recovers completion after a lost response without uploading or creating another job", async () => {
  localStorage.setItem(
    key,
    JSON.stringify({ initiateKey: "fixed", upload_id: "upload-1", parts: [] }),
  );
  call.mockResolvedValueOnce({ ...result, status: "completed" });
  const progress = vi.fn();
  expect(
    await uploadVideo("ep", file, new AbortController().signal, progress),
  ).toMatchObject(result);
  expect(call).toHaveBeenCalledTimes(1);
  expect(call).toHaveBeenCalledWith("/uploads/upload-1");
  expect(progress).toHaveBeenCalledWith(file.size);
  expect(localStorage.getItem(key)).toBeNull();
});

it("replays the same initiation key when its response was lost", async () => {
  call.mockRejectedValueOnce(new TypeError("network connection lost"));
  await expect(
    uploadVideo("ep", file, new AbortController().signal, vi.fn()),
  ).rejects.toThrow("network");
  const saved = JSON.parse(localStorage.getItem(key)!);
  expect(saved.initiateKey).toBeTruthy();
  const abort = new AbortController();
  call.mockImplementationOnce(async () => {
    abort.abort();
    return plan;
  });
  await expect(
    uploadVideo("ep", file, abort.signal, vi.fn()),
  ).rejects.toMatchObject({ name: "AbortError" });
  expect(call.mock.calls[1][1]?.key).toBe(saved.initiateKey);
  expect(call.mock.calls[1][1]?.body).toMatchObject({
    content_type: "video/quicktime",
  });
  expect(JSON.parse(localStorage.getItem(key)!).upload_id).toBe("upload-1");
});

it("restarts an explicitly expired session and refuses to mask ownership failures", async () => {
  localStorage.setItem(
    key,
    JSON.stringify({ initiateKey: "old", upload_id: "expired", parts: [] }),
  );
  call.mockRejectedValueOnce(new ApiError("UPLOAD_EXPIRED", "expired", 410));
  const abort = new AbortController();
  call.mockImplementationOnce(async () => {
    abort.abort();
    return plan;
  });
  await expect(
    uploadVideo("ep", file, abort.signal, vi.fn()),
  ).rejects.toMatchObject({ name: "AbortError" });
  expect(call.mock.calls[1][1]?.key).not.toBe("old");
  call.mockReset();
  call.mockRejectedValueOnce(new ApiError("NOT_FOUND", "not found", 404));
  await expect(
    uploadVideo("ep", file, new AbortController().signal, vi.fn()),
  ).rejects.toMatchObject({ code: "NOT_FOUND" });
  expect(call).toHaveBeenCalledTimes(1);
});

it("sends no request when paused before start", async () => {
  const abort = new AbortController();
  abort.abort();
  await expect(
    uploadVideo("ep", file, abort.signal, vi.fn()),
  ).rejects.toMatchObject({ name: "AbortError" });
  expect(call).not.toHaveBeenCalled();
});

it("skips persisted multipart bytes and safely retries only finalization", async () => {
  localStorage.setItem(
    key,
    JSON.stringify({
      initiateKey: "fixed",
      upload_id: "upload-1",
      parts: [{ PartNumber: 1, ETag: '"part-1"' }],
      uploaded: true,
    }),
  );
  call
    .mockResolvedValueOnce({ ...plan, strategy: "multipart" })
    .mockResolvedValueOnce(result);
  expect(
    await uploadVideo("ep", file, new AbortController().signal, vi.fn()),
  ).toEqual(result);
  expect(call.mock.calls[1]).toEqual([
    "/uploads/upload-1/complete",
    {
      method: "POST",
      key: "complete:upload-1",
      body: { parts: [{ PartNumber: 1, ETag: '"part-1"' }] },
    },
  ]);
});

it('bounds multipart concurrency at three and finalizes sorted ETags after out-of-order completion', async () => {
  const requests: Transport[] = [];
  class Transport {
    upload: {onprogress: ((e:{loaded:number})=>void) | null} = {onprogress:null};
    onload:(()=>void)|null=null;onerror:(()=>void)|null=null;onabort:(()=>void)|null=null;ontimeout:(()=>void)|null=null;
    status=200;timeout=0;url='';body:Blob|null=null;
    open(_method:string,url:string){this.url=url;}
    setRequestHeader(){}
    getResponseHeader(){return `"etag-${this.url.split('/').pop()}"`;}
    send(body:Blob){this.body=body;requests.push(this);}
    abort(){this.onabort?.();}
    finish(){this.upload.onprogress?.({loaded:this.body!.size});this.onload?.();}
  }
  vi.stubGlobal('XMLHttpRequest',Transport);
  call.mockResolvedValueOnce({...plan,strategy:'multipart',part_size:2,parts:[1,2,3,4].map(n=>({part_number:n,url:`https://storage.invalid/${n}`}))});
  call.mockResolvedValueOnce(result);
  const progress=vi.fn();
  const done=uploadVideo('ep',file,new AbortController().signal,progress);
  await vi.waitFor(()=>expect(requests).toHaveLength(3));
  requests[2].finish();await vi.waitFor(()=>expect(requests).toHaveLength(4));
  requests[0].finish();requests[3].finish();requests[1].finish();
  await expect(done).resolves.toMatchObject(result);
  expect(call.mock.calls[1][1]?.body).toEqual({parts:[1,2,3,4].map(n=>({PartNumber:n,ETag:`"etag-${n}"`}))});
  expect(progress.mock.calls.every(([n])=>n>=0&&n<=file.size)).toBe(true);
  expect(localStorage.getItem(key)).toBeNull();
});
