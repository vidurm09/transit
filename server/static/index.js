function renderData(dataList) {
    const busList = document.querySelector(".bus-list");
    busList.innerHTML = "";

    dataList.forEach(stop => {
        var nextArrival;
        if (stop.estimatedArrivalTimes.length > 1) {
            nextArrival = getStringFromTimestamp(stop.estimatedArrivalTimes[1]);
        } else {
            nextArrival = "none";
        }
        const listItem = document.createElement("li");
        const busInfo = document.createElement("div");
        busInfo.classList.add("bus-info");

        const upcomingArrivalTime = stop.estimatedArrivalTimes[0];
        const parsedArrivalTime = new Date(upcomingArrivalTime);
        const minutesUntilArrival = Math.floor((parsedArrivalTime - new Date()) / 60000);
        const busDetails = document.createElement("div");
        busDetails.classList.add("bus-details");
        busDetails.innerHTML = `
            <h2>${stop.busLine} <span class="minsUntilArrival">(${minutesUntilArrival > 0 ? minutesUntilArrival : 0} min) ${stop.destinationName}</span></h2>
            <small>${stop.stopPointName}</small>
        `;

        const arrivalTimes = document.createElement("div");
        arrivalTimes.classList.add("arrival-times");
        arrivalTimes.innerHTML = `
            <p>Arriving: ${getStringFromTimestamp(stop.estimatedArrivalTimes[0])}</p>
            <p>Next: ${nextArrival}</p>
        `;

        busInfo.appendChild(busDetails);
        busInfo.appendChild(arrivalTimes);
        listItem.appendChild(busInfo);
        busList.appendChild(listItem);
    });
}

function updateData() {
    const basePath = window.location.pathname.replace(/\/+$/, "");
    const fullUrl = `${window.location.origin}${basePath}/updateData${window.location.search}`;
    fetch(fullUrl)
        .then(response => {
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }
            return response.json();
        })
        .then(data => {
            if (Array.isArray(data)) {
                renderData(data);
            }
        })
        .catch(error => {
            console.error("Error fetching data: ", error);
        });
}

function getStringFromTimestamp(timestamp) {
    return getStringFromDate(new Date(timestamp));
}

function getStringFromDate(date) {
    const hours = date.getHours();
    const minutes = date.getMinutes().toString().padStart(2, '0');
    const ampm = hours >= 12 ? 'PM' : 'AM';
    const adjustedHours = hours % 12 || 12;
    return `${adjustedHours}:${minutes} ${ampm}`;
}

const fetchData = setInterval(updateData, 10000);
updateData();
