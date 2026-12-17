import '@testing-library/jest-dom/vitest'

// jsdom does not implement layout APIs.
if (!Element.prototype.scrollIntoView) Element.prototype.scrollIntoView = () => {}

// Unmount between tests (Vitest runs without globals, so Testing Library cannot do it itself).
import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'
afterEach(() => cleanup())
