"use strict";

const host = location.hostname.toLowerCase();
const site = [
  ["x.com", "X"], ["twitter.com", "X"], ["instagram.com", "Instagram"],
  ["threads.net", "Threads"], ["threads.com", "Threads"], ["youtube.com", "YouTube"], ["youtu.be", "YouTube"],
  ["tiktok.com", "TikTok"], ["facebook.com", "Facebook"], ["fb.watch", "Facebook"],
].find(([domain]) => host === domain || host.endsWith(`.${domain}`));

if (site) {
  const [domain, source] = site;
  const rules = {
    "x.com": { post: "article[data-testid='tweet']", link: "a[href*='/status/']" },
    "twitter.com": { post: "article[data-testid='tweet']", link: "a[href*='/status/']" },
    "instagram.com": { post: "article", link: "a[href*='/p/'], a[href*='/reel/'], a[href*='/tv/']" },
    "threads.net": { post: "article", link: "a[href*='/post/']" },
    "threads.com": { post: "article", link: "a[href*='/post/']" },
    "youtube.com": {
      post: "ytd-rich-item-renderer, ytd-video-renderer, ytd-compact-video-renderer, ytd-watch-metadata",
      link: "a[href*='/watch'], a[href*='/shorts/']",
    },
    "youtu.be": { post: "ytd-watch-metadata", link: "a[href*='/watch'], a[href*='/shorts/']" },
    "tiktok.com": {
      post: "[data-e2e='recommend-list-item-container'], [data-e2e='video-feed-item']",
      link: "a[href*='/video/']",
    },
    "facebook.com": {
      post: "[role='article']",
      link: "a[href*='/posts/'], a[href*='/videos/'], a[href*='/reel/'], a[href*='/permalink/'], a[href*='/photo/'], a[href*='story.php'], a[href='/watch'], a[href*='/share/']",
    },
    "fb.watch": { post: "body", link: "a[href*='fb.watch/'], a[href*='/watch/']" },
  }[domain] || {
    post: "ytd-watch-metadata",
    link: "a[href*='/watch'], a[href*='/shorts/']",
  };
  const recent = new Map();
  const unlikeWords = /\b(?:unlike|remove like|liked|bỏ thích|đã thích|je n’aime plus|ya no me gusta|gefällt mir nicht mehr|не нравится)\b/i;
  const likeWords = /^(?:like|i like this|thích|j’aime|me gusta|gefällt mir|curtir|нравится|いいね|赞|讚)(?:\b|$)/i;

  function buttonFromEvent(event) {
    return event.composedPath().find((node) =>
      node instanceof Element && (node.matches("button") || node.getAttribute("role") === "button"));
  }

  function isLikeAction(button) {
    const testId = button.getAttribute("data-testid") || "";
    if (testId === "unlike") return false;
    if (testId === "like") return true;
    if (button.getAttribute("aria-pressed") === "true") return false;

    const e2e = button.getAttribute("data-e2e") ||
      button.querySelector("[data-e2e]")?.getAttribute("data-e2e") || "";
    if (source === "TikTok" && /(?:browse-)?like-icon/i.test(e2e)) return !/unlike|liked/i.test(e2e);

    const labels = [button.getAttribute("aria-label"), button.getAttribute("title"),
      button.innerText?.trim()].filter(Boolean).join(" ").replace(/\s+/g, " ").slice(0, 120);
    if (unlikeWords.test(labels)) return false;
    return likeWords.test(labels);
  }

  function currentPagePostLink() {
    const path = location.pathname;
    const isPost = {
      X: /\/status\/\d+\/?$/i.test(path),
      Instagram: /\/(?:p|reel|tv)\/[a-z0-9_-]+\/?$/i.test(path),
      Threads: /\/post\/[a-z0-9_-]+\/?$/i.test(path),
      YouTube: (path === "/watch" && Boolean(new URL(location.href).searchParams.get("v"))) ||
        /^\/shorts\/[a-z0-9_-]+\/?$/i.test(path),
      TikTok: /\/video\/\d+\/?$/i.test(path),
      Facebook: /\/(?:posts|videos|reel|permalink|photo|watch|share)\//i.test(path) ||
        (/\/(?:story|photo)\.php$/i.test(path) &&
          Boolean(new URL(location.href).searchParams.get("story_fbid"))),
    }[source];
    return isPost ? location.href : null;
  }

  function postLink(button, event) {
    if (source === "YouTube" && location.pathname.startsWith("/watch")) return location.href;
    const post = event.composedPath().find((node) =>
      node instanceof Element && node.matches(rules.post)) || button.closest(rules.post);
    if (!post) return null;
    for (const anchor of post.querySelectorAll(rules.link)) {
      const href = anchor.href;
      if (!href) continue;
      try {
        const url = new URL(href);
        if (url.protocol === "https:" && (url.hostname === domain || url.hostname.endsWith(`.${domain}`))) {
          if (source !== "Facebook") url.hash = "";
          return url.href;
        }
      } catch {
        continue;
      }
    }
    return currentPagePostLink();
  }

  document.addEventListener("click", (event) => {
    if (!event.isTrusted) return;
    const button = buttonFromEvent(event);
    if (!button || !isLikeAction(button)) return;
    const url = postLink(button, event);
    if (!url) return;
    const lastSeen = recent.get(url) || 0;
    if (Date.now() - lastSeen < 5000) return;
    recent.set(url, Date.now());
    chrome.runtime.sendMessage({ type: "liked-post", url, source }).catch(() => {});
  }, true);
}
