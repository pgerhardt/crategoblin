# Browser check: the 45s switch reaches the server

Playwright is not installed in the project venv, so this is a by-hand check (run
2026-12-12 in a headless browser against a throwaway app; all 16 uploads got the right kind).

1. Serve a throwaway app: `create_app({"web": {"data_dir": "web", "chunk_mb": 10,
   "max_upload_mb": 5, "poll_seconds": 2, "thumb_px": 40, "max_active_jobs": 50}}, <empty dir>,
   lambda *a: None, start_worker=False)` under uvicorn on 127.0.0.1 (no worker: jobs stay queued).
2. Open /upload in a browser and paste this into the console to pick clips without a file dialog:

   ```js
   window.pick = (names, base) => { const inp = document.getElementById('file'), dt = new DataTransfer();
     names.forEach((n, i) => { const b = new Uint8Array(32 + base + i * 5);
       b.set([0,0,0,0x18,0x66,0x74,0x79,0x70,0x71,0x74,0x20,0x20]); b.fill(base % 250 + i + 1, 12);
       dt.items.add(new File([b], n, {type: 'video/quicktime'})); });
     inp.files = dt.files; inp.dispatchEvent(new Event('change', {bubbles: true})); };
   ```
   (each call needs a different `base`, or the clips count as already sent).
3. Tick the switch, `pick(['A.MOV','B.MOV'], 10)`; untick, `pick(['C.MOV','D.MOV','E.MOV'], 60)`;
   then `pick([...], 120)` and tick the switch while those still upload: they must stay LP.
4. Do the same on the Record page (`POST /visits` with a name first, then `/`).
5. `select name, kind from jobs` in `<dir>/web/jobs.db`: every clip has the kind the switch
   showed when it was picked.
