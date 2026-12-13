export default function (component) {
  var host = component.parentElement;
  var root = host.querySelector('#babel-land');
  if (!root) { return; }

  var canvas = root.querySelector('#bl-canvas');
  var ctx = canvas.getContext('2d');
  var reduce = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  var data = component.data || {};

  var state = root.__babelState || (root.__babelState = {
    rotY: 1.22173,
    cmd: null,
    bound: false,
    glyphs: null,
    dots: null,
    raf: 0,
    visible: true,
    introAt: 0
  });

  var INTRO_MS = 2600;
  var introP = 1;

  function introProgress() {
    if (reduce) { return 1; }
    if (!state.introAt) { state.introAt = window.performance.now(); }
    var p = (window.performance.now() - state.introAt) / INTRO_MS;
    return p >= 1 ? 1 : p;
  }

  function emerge(delay) {
    if (introP >= 1) { return 1; }
    var t = (introP - delay) / 0.42;
    if (t <= 0) { return 0; }
    if (t >= 1) { return 1; }
    return t * t * (3 - 2 * t);
  }

  var W = 0, H = 0, dpr = 1, R = 0, cx = 0, cy = 0;
  var velY = typeof data.speed === 'number' ? data.speed : 0.0045;
  var paused = data.paused === true;
  var drag = false, lx = 0;
  var par = { x: 0, y: 0 }, parTarget = { x: 0, y: 0 };

  if (typeof data.lon === 'number' && data.cmd !== state.cmd) {
    state.cmd = data.cmd;
    state.rotY = -Math.PI / 2 - data.lon * Math.PI / 180;
  }

  var LATIN = 'abcdefghijklmnopqrstuvwxyz';
  var CJK = '跨越巴别塔译文字语言';
  var LAND = '9k7i9i5p9g8m9f6t9d519c7y9bav987997ht975g968d96g0944r937o93fb91gf9142906z90em8z568z838zfq8yio8ydy8xgv8w7f8wf28whz8v8j8u3t8u6q8u208t9n8t4x8tck8t078t7u8s348sar8s618r1b8r8y8r488q758q2f8qa28q5c8p0m8p898p3j8o6g8o1q8o9d8n4n8n7l8n2v8nai8m5s8m128m8p8mgc8l3z8lbm8lj98lej8l268khg8k538kcq8kfn8k3a8jax8jik8j678jdu8j1h8jgr8i4e8ic18ijo8i7b8iey8i2l8hhv8hd58hg28h3p8gbc8giz8ge98g1w8gh68fcg8ffd8f308fan8fia8e5x8edk8e178egi8e458ebs8ejf8dep8d2c8dhm8dcw8cft8c3g8ce08c1n8bgx8b4k8bc78bf48a2r8aae8a5o8adb8ag88a3v89bi89ef89hc88cm88fj883688at886387dq87gn874a87bx87eu86d286fz853m85b985iw856j85e685h3854q84cd84fa842x84ak845u84dh831483ge834183bo83el829v82hi825582cs82fp823c81az816981dw81gt814g81c380f080hx80d77zg47z3r7zbe7z6o7zeb7z9m7zh97y4w7ycj7yfg7y337yaq7y607ydn7xgk7x477xbu7xer7wa17who7w5b7wcy7wfv7w3i7wb57v6f7ve27vgz7v4m7vc97vf67uag7u5q7udd7uga7u3x7tbk7t6u7teh7t9r7the7t517tco7sfl7s387sav7s667sdt7sgq7s4d7rc07rex7ra77r5h7rd47qg17q3o7qbb7qe87qh57p4s7pcf7pfc7pam7p5w7pdj7ogg7o437obq7o707oen7o9x7ohk7n577ncu7nfr7n3e7nb17n6b7ndy7mgv7m4i7mf37mad7l5n7lda7lg77l3u7lbh7lee7khb7k4y7kcl7kfi7k357kas7k627jdp7jgm7j497jbw7jet7ja37i5d7id07ifx7i3k7ib77i6h7ie47hh17h4o7hcb7hf87hai7g5s7gdf7ggc7g407gek7fhh7f547ffo7f3b7fay7fdv7egs7e4f7eez7ehw7d5j7dd67dg37d3q7dbd7dea7d9k7ch77c4u7cch7cfe7cao7c5y7cdl7bgi7b457bbs7bep7b9z7b597afu7a3h7ab47ae17agy794l79c879f5795p79dc78g9783w78bj78eg789q785078cn77fk773777dr774b77by76ev76hs765f76d276fz763m76b975e675h4754r75ce75fb74di74gf744274bp74em739w735673fq733d73dx724h72c472f1725l71d871g5713s71ec714w70cj70fg70do70gl70486zes6za26zhp6z5c6zcz6zfw6y3j6ye36y4n6yca6yf76xah6xde6xgb6x3y6xei6w9s6w526wcp6wfm6wdt6v4d6vc06vey6va86v5i6vd56ug26u3p6ue96u9j6u4t6ucg6tfd6tan6tdk6tgh6t446seo6s9y6s586scv6sfs6rdz6r4j6rc66rf36rad6qda6qg76q3v6qbi6qef6q9p6q4z6pcm6pfj6pat6pdq6pgn6p4a6obx6oeu6oa46o5e6od16ofy6o3l6ob86ne56n4p6ncc6nf96naj6mdg6mgd6m406mbn6mek6m9u6lfp6laz6ldw6l4g6kc36kf06kaa6kd76kg46kbe6jeb6j9l6jci6jff6jap6idm6igj6i466ibt6ieq6ia06hfu6hb46he16h9c6hc96gf66gag6g5q6gdd6gga6gbk6feh6f9r6fco6ffl6fav6eds6e4c6eew6ea66ed36dg06dba6de76d9h6dce6cfb6cal6cgg6c436cbq6cen6b9x6bcu6bfr6bb16bdy6b986a4i6af26aac6ad96ag669bg69ed699n69ck69fh69ar684868bv68et68a367d067fx67b767e4679e67cb66f866ai665s66bm65ej659t655365cq65fn65ax6494644e64c164a864d563g263bd63ea639k63ch63fe62ao62bs62ep629z61cw61ft61b3619a614k60ae605o60bi5zef5z9p5z4z5zcm5zfk5zau5yby5ya55xb95xe65x9g5x4q5xfa5wak5wbo5w9v5w555vcs5vfp5vaz5v965vc45uab5ubf5uec5t9m5t4w5tcj5tfg5taq5sbu5sa15s5b5sfv5rb55r9c5rc95rag5qbl5q9s5pfm5paw5p935pc05oa75og15obb5oe85o9i5nam5nbq5m9y5mfs5mb25l995lgw5lc65lad5kbh5kee5k9o5kcl5kfi5jas5j625jbw5ja35j5d5ib85i6i5i9f5icc5haj5h5t5hbn5g9u5gcr5gay5g685fc25fa95f5j5fbd5e6n5e9k5ech5eap5e5z5dgj5dbt5da05cb45c6e5cgy5cc85caf5bbj5b6t5b9q5bcn5aau5a645abz59ba596k58ce58al585v58gf58bp576z57fq57b0576a56c455bg556q55ck55fh55ar546154bv547553b6536g53ca525r52gb52bl526v51fn51ax516751c150bc506m4zan4z5x4zgh4ybr4y714yfs4yb24x6d4xc74x7h4x5o4wg84wbi4w6s4vat4v634vgn4vbx4v774uhr4ub84u6i4t7m4t5u4tge4tbo4t6y4shi4saz4s694rgt4rc34r7d4rhx4r5k4rbe4q6o4q7s4qap4q5z4pbu4p744ofv4ob54o6f4o7j4ni34n5q4nbk4n6u4m7y4mav4m654mbz4m794lht4lg14lbb4l6l4k7p4k5w4jbq4j704jb14j6b4ic54i7f4hbg4h6q4h7v4gas4g624gbw4g764fb74f6h4e7l4e5s4ebm4e6w4dax4d684cc24c7c4cbd4b6n4b7r4b5y4abs4a7249b3496d49c7497h48bj486t48hd47au476447by467846b9466j45h3457n44bp446z44hj440g443d43b0436a43dx431k439743gu434h43c443jr437e43f143hy42bf426p42h942cj417t41aq41bu417440ho40b6406g3zh03z7k3zi43ybl3y6v3yhf3ycp3xaw3x663x7a3xhu3wbb3w6l3wh63v7q3via3vbr3v713uhl3ub23u6c3tgw3t7g3ti03sbh3s6r3shb3scl3rgn3rbx3r773qhr3qb83q6i3qh23pi63pgd3pbn3o6x3ohh3oay3n683ngs3n7c3nhx3mbe3m6o3mh83mci3lic3lgj3lbt3l733khn3kb43k6e3jgy3ji23ibk3i6u3ihe3hav3hii3h653hgp3h793ght3gba3g6k3fh43fi83egf3ebp3e6z3ehj3db13d6b3dgv3chz3cbg3c6q3bha3bie3b613agl3a753ahp39b6396g39h138i538bm386w37hg376736gr36hv35bc356m34ia34gi326d31i1316s30632y6j2xi72v692vjq2t602r6f2qi32o662njn2j6b2g622b68285y22641ag819hc19cm18fj17dq17gn16bx16eu15hr15d114fy14iv146i14e513h213cc12f912aj11i611dg10gd10bn10ja0zek0z9v0zhi0ycs0yfp0xaz0xim0x690xdw0w960wgt0w4g0vc30vf00u2n0uaa0uhx0u5k0td70tg40s3r0sbe0sj10reb0r1y0r9l0rh80q4v0qci0pff0p320pap0oic0odm0n8w0ngj0m460mbt0leq0l2d0ka00khn0k5a0jcx0i870ifu0i3h0hb40hir0g6f0ge20f1p0f9c0egz0e4m0dc90c7j0bf60b2t';
  var i;

  if (!state.glyphs) {
    var built = [];
    for (i = 0; i < LAND.length; i += 4) {
      var lat = (parseInt(LAND.substr(i, 2), 36) / 2 - 90) * Math.PI / 180;
      var lon = (parseInt(LAND.substr(i + 2, 2), 36) / 2 - 180) * Math.PI / 180;
      var cl = Math.cos(lat);
      var n = i / 4;
      built.push({
        x: cl * Math.cos(lon),
        y: Math.sin(lat),
        z: -cl * Math.sin(lon),
        r: cl,
        ch: n % 13 === 0 ? CJK[((n / 13) | 0) % CJK.length] : LATIN[(n * 7) % 26]
      });
    }
    state.glyphs = built;
  }

  if (!state.dots) {
    var builtDots = [];
    for (i = 0; i < 420; i += 1) {
      var dy = 1 - (i / 419) * 2;
      var dr = Math.sqrt(1 - dy * dy);
      var dth = i * 2.399963 + 0.7;
      builtDots.push({
        x: Math.cos(dth) * dr,
        y: dy,
        z: Math.sin(dth) * dr,
        ch: LATIN[(i * 11) % 26]
      });
    }
    state.dots = builtDots;
  }

  var glyphs = state.glyphs;
  var dots = state.dots;

  function resize() {
    dpr = Math.max(1, Math.min(2, window.devicePixelRatio || 1));
    W = canvas.clientWidth;
    H = canvas.clientHeight;
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    R = Math.min(W, H) * 0.36;
    cx = W / 2 + par.x;
    cy = H / 2 + par.y;
  }

  var o = { x: 0, y: 0, d: 0, s: 1 };
  function proj(p) {
    var c = Math.cos(state.rotY), s = Math.sin(state.rotY);
    var x1 = p.x * c + p.z * s;
    var z1 = -p.x * s + p.z * c;
    var ps = 1 + z1 * 0.26;
    o.x = cx + x1 * ps * R;
    o.y = cy - p.y * ps * R;
    o.d = z1;
    o.s = ps;
  }

  function drawDots(front) {
    var j;
    var size;
    var e = emerge(0.18);
    if (e <= 0) { return; }
    ctx.fillStyle = '#ffffff';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    for (j = 0; j < dots.length; j += 1) {
      proj(dots[j]);
      if (front ? o.d <= 0 : o.d > 0) { continue; }
      if (front) {
        size = R * 0.034 * (0.78 + 0.50 * o.d);
        ctx.globalAlpha = (0.13 + 0.17 * o.d) * e;
      } else {
        size = R * 0.034 * (0.78 - 0.05 * (1 + o.d));
        ctx.globalAlpha = (0.06 + 0.07 * (1 + o.d)) * e;
      }
      ctx.font = '500 ' + size.toFixed(1) + 'px "Helvetica Neue",Helvetica,Arial,"PingFang SC","Microsoft YaHei",sans-serif';
      ctx.fillText(dots[j].ch, o.x, o.y);
    }
    ctx.globalAlpha = 1;
  }

  function drawGlyphs(front) {
    var j;
    var p;
    var size;
    var e;
    var lift;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    for (j = 0; j < glyphs.length; j += 1) {
      p = glyphs[j];
      e = emerge(0.22 + 0.5 * p.r);
      if (e <= 0) { continue; }
      proj(p);
      if (front ? o.d <= 0 : o.d > 0) { continue; }
      lift = (1 - e) * R * 0.07;
      if (front) {
        size = R * 0.05 * (0.64 + 0.76 * o.d);
        ctx.globalAlpha = (0.14 + 0.86 * o.d) * e;
        ctx.fillStyle = '#ffffff';
      } else {
        size = R * 0.05 * (0.80 - 0.05 * (1 + o.d));
        ctx.globalAlpha = (0.24 + 0.16 * (1 + o.d)) * e;
        ctx.fillStyle = '#9a9a9a';
      }
      ctx.font = '600 ' + size.toFixed(1) + 'px "Helvetica Neue",Helvetica,Arial,"PingFang SC","Microsoft YaHei",sans-serif';
      ctx.fillText(p.ch, o.x, o.y + lift);
    }
    ctx.globalAlpha = 1;
  }

  var gq = { x: 0, y: 0, z: 0 };
  function traceCurve(front, fn) {
    var started = false;
    var j;
    for (j = 0; j <= 96; j += 1) {
      proj(fn(j, gq));
      var vis = front ? o.d > 0 : o.d <= 0;
      if (vis) {
        if (!started) { ctx.moveTo(o.x, o.y); started = true; } else { ctx.lineTo(o.x, o.y); }
      } else if (started) {
        ctx.stroke();
        ctx.beginPath();
        started = false;
      }
    }
    if (started) { ctx.stroke(); }
  }

  function drawGraticule(front) {
    var lat;
    var lon;
    var e = emerge(0.12);
    if (e <= 0) { return; }
    ctx.lineWidth = 1;
    ctx.strokeStyle = front ? 'rgba(255,255,255,0.10)' : 'rgba(255,255,255,0.04)';
    ctx.globalAlpha = e;
    for (lat = -60; lat <= 60; lat += 30) {
      (function (la) {
        var cl = Math.cos(la);
        var sl = Math.sin(la);
        ctx.beginPath();
        traceCurve(front, function (t, p) {
          var a = (t / 96) * 6.2832;
          p.x = cl * Math.cos(a);
          p.y = sl;
          p.z = -cl * Math.sin(a);
          return p;
        });
      })(lat * Math.PI / 180);
    }
    for (lon = 0; lon < 360; lon += 30) {
      (function (lo) {
        var cx2 = Math.cos(lo);
        var sx2 = Math.sin(lo);
        ctx.beginPath();
        traceCurve(front, function (t, p) {
          var lb = (-90 + (t / 96) * 180) * Math.PI / 180;
          var cl = Math.cos(lb);
          p.x = cl * cx2;
          p.y = Math.sin(lb);
          p.z = -cl * sx2;
          return p;
        });
      })(lon * Math.PI / 180);
    }
    ctx.globalAlpha = 1;
  }

  function drawTower() {
    var top = cy - R * 1.34;
    var bottom = cy + R * 1.24;
    var span = bottom - top;
    var tiers = 9;
    var th = span / tiers;
    var hw0 = R * 0.30;
    var hw1 = R * 0.055;
    var i2;
    var k2;
    var f0;
    var f1;
    var yb;
    var yt;
    var hw;
    var hwTop;
    var g;
    var rise = emerge(0);

    ctx.save();
    if (rise < 1) {
      ctx.beginPath();
      ctx.rect(0, bottom - span * rise, W, span * rise);
      ctx.clip();
    }

    var glow = ctx.createRadialGradient(cx, cy, 0, cx, cy, R * 1.05);
    glow.addColorStop(0, 'rgba(180,150,105,0.22)');
    glow.addColorStop(1, 'rgba(180,150,105,0)');
    ctx.fillStyle = glow;
    ctx.fillRect(cx - R * 1.2, cy - R * 1.2, R * 2.4, R * 2.4);

    for (i2 = 0; i2 < tiers; i2 += 1) {
      f0 = i2 / tiers;
      f1 = (i2 + 1) / tiers;
      yb = bottom - f0 * span;
      yt = bottom - f1 * span;
      hw = hw0 + (hw1 - hw0) * f0;
      hwTop = hw0 + (hw1 - hw0) * f1;

      g = ctx.createLinearGradient(cx - hw, 0, cx + hw, 0);
      g.addColorStop(0, '#1c1712');
      g.addColorStop(0.32, '#b39a72');
      g.addColorStop(0.55, '#6f5d46');
      g.addColorStop(1, '#16120e');
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.moveTo(cx - hw, yb);
      ctx.lineTo(cx - hwTop, yt);
      ctx.lineTo(cx + hwTop, yt);
      ctx.lineTo(cx + hw, yb);
      ctx.closePath();
      ctx.fill();

      var arches = Math.max(3, 9 - Math.floor(f0 * 5));
      var aw = (hw * 2) / (arches * 1.5);
      var ah = th * 0.44;
      var baseY = yb - th * 0.16;
      ctx.fillStyle = 'rgba(8,6,4,0.62)';
      for (k2 = 0; k2 < arches; k2 += 1) {
        var ang = (k2 / arches) * 6.2832 + state.rotY;
        var vis = Math.cos(ang);
        if (vis <= 0.05) { continue; }
        var ax = cx + Math.sin(ang) * hw * 0.92;
        var w = aw * vis;
        ctx.beginPath();
        ctx.moveTo(ax - w / 2, baseY);
        ctx.lineTo(ax - w / 2, baseY - ah * 0.55);
        ctx.arc(ax, baseY - ah * 0.55, w / 2, Math.PI, 0);
        ctx.lineTo(ax + w / 2, baseY);
        ctx.closePath();
        ctx.fill();
      }

      ctx.strokeStyle = 'rgba(226,202,160,0.55)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.ellipse(cx, yt, hwTop, hwTop * 0.2, 0, 0, 6.2832);
      ctx.stroke();
    }

    ctx.strokeStyle = 'rgba(232,208,165,0.5)';
    ctx.lineWidth = 1.6;
    var started = false;
    for (var s = 0; s <= 140; s += 1) {
      var p = s / 140;
      var py = bottom - p * span;
      var phw = hw0 + (hw1 - hw0) * p;
      var pang = p * 18 + state.rotY;
      var px = cx + Math.sin(pang) * phw * 1.02;
      if (Math.cos(pang) > 0) {
        if (!started) { ctx.beginPath(); ctx.moveTo(px, py); started = true; } else { ctx.lineTo(px, py); }
      } else if (started) {
        ctx.stroke();
        started = false;
      }
    }
    if (started) { ctx.stroke(); }
    ctx.restore();
  }

  function frame() {
    introP = introProgress();
    ctx.clearRect(0, 0, W, H);

    var halo = ctx.createRadialGradient(cx, cy, R * 0.2, cx, cy, R * 1.15);
    halo.addColorStop(0, 'rgba(255,255,255,0.05)');
    halo.addColorStop(1, 'rgba(255,255,255,0)');
    ctx.fillStyle = halo;
    ctx.fillRect(0, 0, W, H);

    ctx.strokeStyle = 'rgba(255,255,255,0.10)';
    ctx.lineWidth = 1;
    ctx.globalAlpha = emerge(0.05);
    ctx.beginPath();
    ctx.arc(cx, cy, R * 1.01, 0, 6.2832);
    ctx.stroke();
    ctx.globalAlpha = 1;

    drawGraticule(false);
    drawDots(false);
    drawGlyphs(false);
    drawTower();
    drawGraticule(true);
    drawDots(true);
    drawGlyphs(true);
  }

  function centerLon() {
    return ((-90 - state.rotY * 180 / Math.PI) % 360 + 540) % 360 - 180;
  }

  function loop() {
    if (!root.isConnected) { return; }
    if (!drag && !paused && state.visible) { state.rotY += velY; }
    par.x += (parTarget.x - par.x) * 0.08;
    par.y += (parTarget.y - par.y) * 0.08;
    cx = W / 2 + par.x;
    cy = H / 2 + par.y;
    if (state.visible) { frame(); }
    state.raf = window.requestAnimationFrame(loop);
  }

  function onDown(event) {
    drag = true;
    lx = event.clientX;
    if (canvas.setPointerCapture) { canvas.setPointerCapture(event.pointerId); }
  }

  function onMove(event) {
    var rect = canvas.getBoundingClientRect();
    parTarget.x = -((event.clientX - rect.left) / W - 0.5) * 16;
    parTarget.y = -((event.clientY - rect.top) / H - 0.5) * 10;
    if (drag) {
      state.rotY += (event.clientX - lx) * 0.008;
      lx = event.clientX;
    }
    if (reduce) {
      cx = W / 2 + parTarget.x;
      cy = H / 2 + parTarget.y;
      frame();
    }
  }

  function onUp() {
    if (!drag) { return; }
    drag = false;
    if (data.report && component.setTriggerValue) {
      component.setTriggerValue('lon', Math.round(centerLon()));
    }
  }

  function onLeave() {
    parTarget.x = 0;
    parTarget.y = 0;
  }

  function onWindowResize() {
    resize();
    frame();
  }

  if (!state.bound) {
    state.bound = true;
    canvas.addEventListener('pointerdown', onDown);
    canvas.addEventListener('pointermove', onMove);
    canvas.addEventListener('pointerup', onUp);
    canvas.addEventListener('pointercancel', onUp);
    canvas.addEventListener('pointerleave', onLeave);
  }

  var resizeObserver = null;
  if (window.ResizeObserver) {
    resizeObserver = new ResizeObserver(onWindowResize);
    resizeObserver.observe(canvas);
  } else {
    window.addEventListener('resize', onWindowResize);
  }

  var intersection = null;
  if (window.IntersectionObserver) {
    intersection = new IntersectionObserver(function (entries) {
      state.visible = entries[entries.length - 1].isIntersecting;
    }, { threshold: 0.01 });
    intersection.observe(canvas);
  }

  resize();
  frame();
  if (!reduce) { state.raf = window.requestAnimationFrame(loop); }

  return function () {
    if (state.raf) { window.cancelAnimationFrame(state.raf); state.raf = 0; }
    canvas.removeEventListener('pointerdown', onDown);
    canvas.removeEventListener('pointermove', onMove);
    canvas.removeEventListener('pointerup', onUp);
    canvas.removeEventListener('pointercancel', onUp);
    canvas.removeEventListener('pointerleave', onLeave);
    state.bound = false;
    if (resizeObserver) { resizeObserver.disconnect(); }
    if (!resizeObserver) { window.removeEventListener('resize', onWindowResize); }
    if (intersection) { intersection.disconnect(); }
  };
}
