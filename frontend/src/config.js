/**
 * App config from environment.
 * Single source for dev, local, and cloud (REACT_APP_*).
 */
export const API_URL = process.env.REACT_APP_API_URL || 'http://localhost:8000';
export const ENV = process.env.NODE_ENV || 'development';

const appConfig = { API_URL, ENV };
export default appConfig;
