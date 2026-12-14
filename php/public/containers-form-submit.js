document.addEventListener("DOMContentLoaded", function () {
    const optionsForm = document.getElementById('options-form');
    // Don't run if the expected form isn't present.
    if (optionsForm === null) {
        return;
    }

    // Hide submit button initially
    const optionsFormSubmit = document.querySelectorAll(".options-form-submit");
    optionsFormSubmit.forEach(element => {
        element.style.display = 'none';
    });

    const communityFormSubmit = document.getElementById("community-form-submit");
    communityFormSubmit.style.display = 'none';

    // Store initial states for all checkboxes
    const initialStateOptionsContainers = {};
    const initialStateCommunityContainers = {};
    const optionsContainersCheckboxes = document.querySelectorAll("#options-form input[type='checkbox']");
    const communityContainersCheckboxes = document.querySelectorAll("#community-form input[type='checkbox']");

    // Office suite radio buttons
    const officeSuiteChoiceList = optionsForm.elements['office_suite_choice'];
    const initialOfficeSelection = document.getElementById('initial-office-suite')?.value ?? '';

    optionsContainersCheckboxes.forEach(checkbox => {
        initialStateOptionsContainers[checkbox.id] = checkbox.checked;  // Use checked property to capture actual initial state
    });

    communityContainersCheckboxes.forEach(checkbox => {
        initialStateCommunityContainers[checkbox.id] = checkbox.checked;  // Use checked property to capture actual initial state
    });

    // Function to compare current states to initial states
    function checkForOptionContainerChanges() {
        let hasChanges = false;

        optionsContainersCheckboxes.forEach(checkbox => {
            if (checkbox.checked !== initialStateOptionsContainers[checkbox.id]) {
                hasChanges = true;
            }
        });

        if (officeSuiteChoiceList) {
            if (officeSuiteChoiceList.value !== initialOfficeSelection) {
                hasChanges = true;
            }
        }

        // Show or hide submit button based on changes
        optionsFormSubmit.forEach(element => {
            element.style.display = hasChanges ? 'block' : 'none';
        });
    }

    // Function to compare current states to initial states
    function checkForCommunityContainerChanges() {
        let hasChanges = false;

        communityContainersCheckboxes.forEach(checkbox => {
            if (checkbox.checked !== initialStateCommunityContainers[checkbox.id]) {
                hasChanges = true;
            }
        });

        // Show or hide submit button based on changes
        communityFormSubmit.style.display = hasChanges ? 'block' : 'none';
    }

    // Event listener to trigger visibility check on each change
    optionsContainersCheckboxes.forEach(checkbox => {
        checkbox.addEventListener("change", checkForOptionContainerChanges);
    });

    communityContainersCheckboxes.forEach(checkbox => {
        checkbox.addEventListener("change", checkForCommunityContainerChanges);
    });

    // Custom behaviors for specific options
    function handleTalkVisibility() {
        const talkRecording = document.getElementById("talk-recording");
        if (document.getElementById("talk").checked) {
            talkRecording.disabled = false;
        } else {
            talkRecording.checked = false;
            talkRecording.disabled = true;
        }
        checkForOptionContainerChanges();  // Check changes after toggling Talk Recording
    }

    function handleDockerSocketProxyWarning() {
        if (document.getElementById("docker-socket-proxy").checked) {
            alert('⚠️ El contenedor Docker Socket Proxy está obsoleto. Usa HaRP (proxy inverso de alta disponibilidad para ExApps) en su lugar.');
            document.getElementById("docker-socket-proxy").checked = false
        }
    }

    function handleOnlyofficeWarning() {
        if (document.getElementById("office-onlyoffice").checked) {
            alert('⚠️ El contenedor ONLYOFFICE está obsoleto. Usa la oficina con Euro-Office en su lugar.');
            document.getElementById("office-onlyoffice").checked = false
        }
    }

    function handleHarpWarning() {
        if (document.getElementById("harp").checked) {
            alert('⚠️ ¡Advertencia! Activar este contenedor puede traer problemas de seguridad, ya que expone el socket de Docker y todos sus privilegios al contenedor HaRP. Actívalo solo si estás seguro de lo que haces.');
            document.getElementById("docker-socket-proxy").checked = false
        }
    }

    // Initialize event listeners for specific behaviors
    document.getElementById("talk").addEventListener('change', handleTalkVisibility);
    document.getElementById("docker-socket-proxy").addEventListener('change', handleDockerSocketProxyWarning);
    if (document.getElementById("harp")) {
        document.getElementById("harp").addEventListener('change', handleHarpWarning);
    }
    if (document.getElementById("office-onlyoffice")) {
        document.getElementById("office-onlyoffice").addEventListener('change', handleOnlyofficeWarning);
    }

    // Initialize talk-recording visibility on page load
    handleTalkVisibility();  // Ensure talk-recording is correctly initialized

    // Add event listeners for office suite radio buttons
    officeSuiteChoiceList?.forEach((elem) => elem.addEventListener('change', checkForOptionContainerChanges));

    // Initial call to check for changes
    checkForOptionContainerChanges();
    checkForCommunityContainerChanges();
});
