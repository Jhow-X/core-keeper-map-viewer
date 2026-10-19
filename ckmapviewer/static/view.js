// The map canvas: a camera over world coordinates (x right, y up, one unit
// per tile) with mouse, touch and keyboard navigation. Drawing itself is
// the app's, through onDraw.

export const MIN_ZOOM = 1 / 16;
export const MAX_ZOOM = 64;

const WHEEL_STEP = 1.0015;
const CLICK_SLOP = 5;

export class Viewport {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.cam = { x: 0, y: 0, zoom: 1 };
    this.width = 0;
    this.height = 0;
    this.dpr = 1;
    this.onDraw = null;
    this.onHover = null;
    this.onClick = null;
    this.onCameraChange = null;
    this._pending = false;
    this._pointers = new Map();
    this._previous = null;
    this._travel = 0;
    this._listen();
    new ResizeObserver(() => this.resize()).observe(canvas);
    this.resize();
  }

  resize() {
    const rect = this.canvas.getBoundingClientRect();
    this.dpr = window.devicePixelRatio || 1;
    this.width = rect.width;
    this.height = rect.height;
    this.canvas.width = Math.max(1, Math.round(rect.width * this.dpr));
    this.canvas.height = Math.max(1, Math.round(rect.height * this.dpr));
    this.requestDraw();
  }

  /** CSS pixels on the canvas -> world coordinates. */
  toWorld(sx, sy) {
    return {
      x: (sx - this.width / 2) / this.cam.zoom + this.cam.x,
      y: this.cam.y - (sy - this.height / 2) / this.cam.zoom,
    };
  }

  /** World coordinates -> CSS pixels on the canvas. */
  toScreen(wx, wy) {
    return {
      x: (wx - this.cam.x) * this.cam.zoom + this.width / 2,
      y: (this.cam.y - wy) * this.cam.zoom + this.height / 2,
    };
  }

  zoomAt(sx, sy, zoom) {
    const before = this.toWorld(sx, sy);
    this.cam.zoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom));
    const after = this.toWorld(sx, sy);
    this.cam.x += before.x - after.x;
    this.cam.y += before.y - after.y;
    this._changed();
  }

  zoomBy(factor) {
    this.zoomAt(this.width / 2, this.height / 2, this.cam.zoom * factor);
  }

  panBy(dx, dy) {
    this.cam.x -= dx / this.cam.zoom;
    this.cam.y += dy / this.cam.zoom;
    this._changed();
  }

  centerOn(wx, wy, zoom = this.cam.zoom) {
    this.cam.x = wx;
    this.cam.y = wy;
    this.cam.zoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom));
    this._changed();
  }

  /** Frames a world rectangle {x0, y0, x1, y1}. */
  fit(bounds) {
    if (!bounds || !this.width) return;
    const pad = 32;
    const zoom = Math.min(
      (this.width - pad * 2) / Math.max(1, bounds.x1 - bounds.x0),
      (this.height - pad * 2) / Math.max(1, bounds.y1 - bounds.y0),
    );
    this.centerOn((bounds.x0 + bounds.x1) / 2, (bounds.y0 + bounds.y1) / 2, zoom);
  }

  requestDraw() {
    if (this._pending) return;
    this._pending = true;
    requestAnimationFrame(() => {
      this._pending = false;
      const ctx = this.ctx;
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
      this.onDraw?.(ctx, this);
    });
  }

  _changed() {
    this.onCameraChange?.();
    this.requestDraw();
  }

  _position(event) {
    const rect = this.canvas.getBoundingClientRect();
    return { x: event.clientX - rect.left, y: event.clientY - rect.top };
  }

  _gesture() {
    const points = [...this._pointers.values()];
    const cx = points.reduce((sum, p) => sum + p.x, 0) / points.length;
    const cy = points.reduce((sum, p) => sum + p.y, 0) / points.length;
    const spread = points.length > 1 ? Math.hypot(points[0].x - points[1].x, points[0].y - points[1].y) : 0;
    return { cx, cy, spread, count: points.length };
  }

  _listen() {
    const canvas = this.canvas;
    canvas.addEventListener("pointerdown", (event) => {
      canvas.setPointerCapture(event.pointerId);
      this._pointers.set(event.pointerId, this._position(event));
      this._previous = this._gesture();
      if (this._pointers.size === 1) this._travel = 0;
    });
    canvas.addEventListener("pointermove", (event) => {
      const position = this._position(event);
      if (!this._pointers.has(event.pointerId)) {
        this.onHover?.(position.x, position.y);
        return;
      }
      this._pointers.set(event.pointerId, position);
      const now = this._gesture();
      const before = this._previous;
      if (before && before.count === now.count) {
        this._travel += Math.hypot(now.cx - before.cx, now.cy - before.cy);
        if (this._travel > CLICK_SLOP || now.count > 1) {
          canvas.classList.add("dragging");
          this.panBy(now.cx - before.cx, now.cy - before.cy);
          if (now.count > 1 && before.spread > 0) this.zoomAt(now.cx, now.cy, this.cam.zoom * (now.spread / before.spread));
        }
      }
      this._previous = now;
    });
    const release = (event) => {
      if (!this._pointers.has(event.pointerId)) return;
      const position = this._position(event);
      this._pointers.delete(event.pointerId);
      this._previous = this._pointers.size ? this._gesture() : null;
      if (!this._pointers.size) {
        canvas.classList.remove("dragging");
        if (event.type === "pointerup" && this._travel <= CLICK_SLOP) this.onClick?.(position.x, position.y);
      }
    };
    canvas.addEventListener("pointerup", release);
    canvas.addEventListener("pointercancel", release);
    canvas.addEventListener("pointerleave", () => {
      if (!this._pointers.size) this.onHover?.(null, null);
    });
    canvas.addEventListener("wheel", (event) => {
      event.preventDefault();
      const position = this._position(event);
      const lines = event.deltaMode === 1 ? 33 : event.deltaMode === 2 ? 400 : 1;
      this.zoomAt(position.x, position.y, this.cam.zoom * Math.pow(WHEEL_STEP, -event.deltaY * lines));
    }, { passive: false });
    canvas.addEventListener("dblclick", (event) => {
      const position = this._position(event);
      this.zoomAt(position.x, position.y, this.cam.zoom * (event.shiftKey ? 0.5 : 2));
    });
    window.addEventListener("keydown", (event) => {
      if (event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement || event.ctrlKey || event.metaKey) return;
      if (!this.canvas.offsetParent) return; // map hidden (inventory editor)
      const step = 80;
      const actions = {
        "+": () => this.zoomBy(1.5), "=": () => this.zoomBy(1.5), "-": () => this.zoomBy(1 / 1.5),
        ArrowLeft: () => this.panBy(step, 0), ArrowRight: () => this.panBy(-step, 0),
        ArrowUp: () => this.panBy(0, step), ArrowDown: () => this.panBy(0, -step),
      };
      const action = actions[event.key];
      if (action) {
        event.preventDefault();
        action();
      }
    });
  }
}
