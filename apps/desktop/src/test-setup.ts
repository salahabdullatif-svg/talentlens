import '@testing-library/jest-dom/vitest'

// jsdom does not implement layout APIs.
if (!Element.prototype.scrollIntoView) Element.prototype.scrollIntoView = () => {}
