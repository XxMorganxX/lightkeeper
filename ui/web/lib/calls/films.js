// Videos.
import { call } from '../call.js';

export default {
  filmVideo: (kind, id) => call(`/api/v1/films/${encodeURIComponent(kind)}/${encodeURIComponent(id)}/video`, { as: 'blob' }),
};
