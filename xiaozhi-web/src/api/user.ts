import request from './request';

export function getUserInfo(signal?: AbortSignal) {
  return request.get('/user/info', { signal });
}

export function updatePassword(currentPassword: string, newPassword: string) {
  return request.put('/user/password', { currentPassword, newPassword });
}

export function getBotConfig(signal?: AbortSignal) {
  return request.get('/user/config', { signal });
}

export function getWakeWordStatus(signal?: AbortSignal) {
  return request.get('/user/wake-word-status', { signal });
}

export function saveBotConfig(data: Record<string, string>) {
  return request.put('/user/config', data);
}
