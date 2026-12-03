'use strict';

const LMS = 'stranske/learning-management-system';
const MARKER = '<!-- workflows-native-no-impact-delivery/v1 -->';

const trailers = [
  /^Native no-impact producer run: [1-9][0-9]*$/,
  /^Native no-impact producer attempt: [1-9][0-9]*$/,
  /^Native no-impact source receipt run: [1-9][0-9]*$/,
  /^Native no-impact archive SHA256: [a-f0-9]{64}$/,
  /^Native no-impact ownership policy SHA256: [a-f0-9]{64}$/,
];

function classifyNativeDelivery({ head, body, commit }) {
  if (!/^[a-f0-9]{40}$/.test(head || '') || typeof body !== 'string'
      || commit?.sha !== head || typeof commit.commit?.message !== 'string'
      || !commit.commit.message.trim() || typeof commit.commit.verification?.verified !== 'boolean'
      || typeof commit.commit.verification.reason !== 'string'
      || ['', 'missing', 'unknown'].includes(commit.commit.verification.reason)) return 'unreadable';

  const markerCount = body.split(MARKER).length - 1;
  const observed = commit.commit.message.split(/\r?\n/).filter(line => /^Native no-impact\b/i.test(line.trim()));
  if (!markerCount && !observed.length) return 'ordinary';
  if (markerCount !== 1 || observed.length !== trailers.length
      || trailers.some(rule => observed.filter(line => rule.test(line)).length !== 1)
      || commit.commit.verification?.verified !== true || commit.commit.verification.reason !== 'valid') {
    return 'conflict';
  }
  return 'native';
}

module.exports = { LMS, MARKER, classifyNativeDelivery };
